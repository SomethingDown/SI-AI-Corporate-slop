from decimal import Decimal

from django.contrib.auth.hashers import check_password as django_check_password
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, Sum

from .tools import reservation_overlaps_indisponibilite


class Residence(models.Model):
    STATUT_CHOICES = [
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('travaux', 'Under renovation'),
    ]

    id_residence = models.BigAutoField(primary_key=True)
    nom = models.CharField(max_length=150)
    adresse = models.CharField(max_length=255)
    borough = models.CharField(max_length=100)
    postcode = models.CharField(max_length=20)
    telephone = models.CharField(max_length=30)
    email = models.EmailField()
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='active')

    class Meta:
        verbose_name = 'Residence'
        verbose_name_plural = 'Residences'

    def __str__(self):
        return self.nom


class Batiment(models.Model):
    id_batiment = models.BigAutoField(primary_key=True)
    residence = models.ForeignKey(Residence, on_delete=models.CASCADE, related_name='batiments')
    nom = models.CharField(max_length=100)
    adresse = models.CharField(max_length=255)

    class Meta:
        verbose_name = 'Building'
        verbose_name_plural = 'Buildings'

    def __str__(self):
        return f'{self.residence.nom} - {self.nom}'


class Etage(models.Model):
    id_etage = models.BigAutoField(primary_key=True)
    batiment = models.ForeignKey(Batiment, on_delete=models.CASCADE, related_name='etages')
    numero = models.IntegerField()

    class Meta:
        verbose_name = 'Floor'
        verbose_name_plural = 'Floors'

    def __str__(self):
        return f'{self.batiment} - Floor {self.numero}'


class TypeLogement(models.Model):
    id_type = models.BigAutoField(primary_key=True)
    libelle = models.CharField(max_length=100, unique=True)
    capacite_max = models.PositiveIntegerField()

    class Meta:
        verbose_name = 'Accommodation Type'
        verbose_name_plural = 'Accommodation Types'

    def clean(self):
        if self.capacite_max is not None and self.capacite_max < 1:
            raise ValidationError({'capacite_max': 'Maximum capacity must be at least 1.'})

    def __str__(self):
        return self.libelle


class Equipement(models.Model):
    id_equipement = models.BigAutoField(primary_key=True)
    nom = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Amenity'
        verbose_name_plural = 'Amenities'

    def __str__(self):
        return self.nom


class UniteLogement(models.Model):
    STATUT_CHOICES = [
        ('disponible', 'Available'),
        ('reservee', 'Reserved'),
        ('occupee', 'Occupied'),
        ('maintenance', 'Under maintenance'),
        ('indisponible', 'Unavailable'),
    ]

    id_unite = models.BigAutoField(primary_key=True)
    etage = models.ForeignKey(Etage, on_delete=models.PROTECT, related_name='unites')
    type_logement = models.ForeignKey(TypeLogement, on_delete=models.PROTECT, related_name='unites')
    equipements = models.ManyToManyField(Equipement, blank=True, related_name='unites')
    numero = models.CharField(max_length=50)
    capacite = models.PositiveIntegerField()
    superficie = models.DecimalField(max_digits=8, decimal_places=2)
    salle_bain_privee = models.BooleanField(default=False)
    mobilier = models.TextField(blank=True)
    accessibilite = models.BooleanField(default=False)
    description = models.TextField(blank=True)
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='disponible')

    class Meta:
        verbose_name = 'Housing Unit'
        verbose_name_plural = 'Housing Units'

    def clean(self):
        if self.capacite is not None and self.capacite < 1:
            raise ValidationError({'capacite': 'Capacity must be at least 1.'})
        if self.superficie is not None and self.superficie <= Decimal('0'):
            raise ValidationError({'superficie': 'Area must be strictly positive.'})
        if self.type_logement_id and self.capacite is not None:
            if self.capacite > self.type_logement.capacite_max:
                raise ValidationError({'capacite': 'Capacity exceeds the maximum capacity of this accommodation type.'})

    def __str__(self):
        return f'Unit {self.numero}'


class Tarif(models.Model):
    PERIODICITE_CHOICES = [
        ('hebdomadaire', 'Weekly'),
        ('mensuel', 'Monthly'),
        ('trimestriel', 'Quarterly'),
        ('semestriel', 'Semi-annual'),
        ('annuel', 'Annual'),
    ]

    id_tarif = models.BigAutoField(primary_key=True)
    residence = models.ForeignKey(Residence, on_delete=models.CASCADE, related_name='tarifs')
    montant = models.DecimalField(max_digits=10, decimal_places=2)
    periodicite = models.CharField(max_length=30, choices=PERIODICITE_CHOICES, default='mensuel')
    date_debut = models.DateField()
    date_fin = models.DateField(null=True, blank=True)
    charges_incluses = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'Rate'
        verbose_name_plural = 'Rates'

    def clean(self):
        if self.montant is not None and self.montant <= Decimal('0'):
            raise ValidationError({'montant': 'Rate amount must be strictly positive.'})
        if self.date_debut and self.date_fin and self.date_fin < self.date_debut:
            raise ValidationError({'date_fin': 'End date must be on or after start date.'})

    def __str__(self):
        return f'{self.residence.nom} - {self.montant} ({self.periodicite})'


class PeriodeIndisponibilite(models.Model):
    id_periode = models.BigAutoField(primary_key=True)
    unite_logement = models.ForeignKey(UniteLogement, on_delete=models.CASCADE, related_name='periodes_indisponibilite')
    date_debut = models.DateField()
    date_fin = models.DateField()
    motif = models.CharField(max_length=255)

    class Meta:
        verbose_name = "Unavailability Period"
        verbose_name_plural = "Unavailability Periods"

    def clean(self):
        if self.date_debut and self.date_fin and self.date_fin < self.date_debut:
            raise ValidationError({'date_fin': 'End date must be on or after start date.'})

    def __str__(self):
        return f'{self.unite_logement.numero}: {self.date_debut} - {self.date_fin}'


class HistoriqueStatut(models.Model):
    id_historique = models.BigAutoField(primary_key=True)
    unite_logement = models.ForeignKey(UniteLogement, on_delete=models.CASCADE, related_name='historiques_statut')
    ancien_statut = models.CharField(max_length=30)
    nouveau_statut = models.CharField(max_length=30)
    date_changement = models.DateTimeField()

    class Meta:
        verbose_name = 'Status History'
        verbose_name_plural = 'Status Histories'

    def __str__(self):
        return f'{self.unite_logement.numero}: {self.ancien_statut} -> {self.nouveau_statut}'


class Universite(models.Model):
    id_universite = models.BigAutoField(primary_key=True)
    nom = models.CharField(max_length=150, unique=True)
    adresse = models.CharField(max_length=255)
    site_web = models.URLField(blank=True)

    class Meta:
        verbose_name = 'University'
        verbose_name_plural = 'Universities'

    def __str__(self):
        return self.nom


class Etudiant(models.Model):
    id_etudiant = models.BigAutoField(primary_key=True)
    universite = models.ForeignKey(Universite, on_delete=models.SET_NULL, null=True, blank=True, related_name='etudiants')
    nom = models.CharField(max_length=100)
    prenom = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    telephone = models.CharField(max_length=30)
    adresse = models.CharField(max_length=255)
    numero_etudiant = models.CharField(max_length=50, unique=True)
    formation = models.CharField(max_length=150)
    niveau_etude = models.CharField(max_length=100)
    date_debut_formation = models.DateField()

    class Meta:
        verbose_name = 'Student'
        verbose_name_plural = 'Students'

    def __str__(self):
        return f'{self.prenom} {self.nom} ({self.numero_etudiant})'


class ContactUrgence(models.Model):
    id_contact = models.BigAutoField(primary_key=True)
    etudiant = models.ForeignKey(Etudiant, on_delete=models.CASCADE, related_name='contacts_urgence')
    nom = models.CharField(max_length=100)
    prenom = models.CharField(max_length=100)
    telephone = models.CharField(max_length=30)
    relation = models.CharField(max_length=100)

    class Meta:
        verbose_name = "Emergency Contact"
        verbose_name_plural = "Emergency Contacts"

    def __str__(self):
        return f'{self.prenom} {self.nom} ({self.relation})'


class Garant(models.Model):
    STATUT_CHOICES = [
        ('en_attente', 'Pending'),
        ('verifie', 'Verified'),
        ('refuse', 'Rejected'),
    ]

    id_garant = models.BigAutoField(primary_key=True)
    nom = models.CharField(max_length=100)
    prenom = models.CharField(max_length=100)
    relation = models.CharField(max_length=100)
    adresse = models.CharField(max_length=255)
    telephone = models.CharField(max_length=30)
    email = models.EmailField()
    statut_verification = models.CharField(max_length=30, choices=STATUT_CHOICES, default='en_attente')

    class Meta:
        verbose_name = 'Guarantor'
        verbose_name_plural = 'Guarantors'

    def __str__(self):
        return f'{self.prenom} {self.nom}'


class Candidature(models.Model):
    STATUT_CHOICES = [
        ('soumise', 'Submitted'),
        ('en_etude', 'Under review'),
        ('acceptee', 'Accepted'),
        ('refusee', 'Rejected'),
        ('annulee', 'Cancelled'),
    ]

    id_candidature = models.BigAutoField(primary_key=True)
    etudiant = models.ForeignKey(Etudiant, on_delete=models.CASCADE, related_name='candidatures')
    garants = models.ManyToManyField(Garant, blank=True, related_name='candidatures')
    date_soumission = models.DateField()
    date_arrivee = models.DateField()
    duree_souhaitee = models.PositiveIntegerField()
    budget = models.DecimalField(max_digits=10, decimal_places=2)
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='soumise')
    date_decision = models.DateField(null=True, blank=True)
    motif_refus = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Application'
        verbose_name_plural = 'Applications'

    def clean(self):
        if self.duree_souhaitee is not None and self.duree_souhaitee < 1:
            raise ValidationError({'duree_souhaitee': 'Desired duration must be at least 1.'})
        if self.budget is not None and self.budget < Decimal('0'):
            raise ValidationError({'budget': 'Budget cannot be negative.'})
        if self.date_soumission and self.date_decision and self.date_decision < self.date_soumission:
            raise ValidationError({'date_decision': 'Decision date must be on or after submission date.'})

    def __str__(self):
        return f'Application #{self.id_candidature} - {self.etudiant}'


class Preference(models.Model):
    id_preference = models.BigAutoField(primary_key=True)
    candidature = models.ForeignKey(Candidature, on_delete=models.CASCADE, related_name='preferences')
    type_logement = models.ForeignKey(TypeLogement, on_delete=models.SET_NULL, null=True, blank=True, related_name='preferences')
    rang = models.PositiveIntegerField()
    borough_souhaite = models.CharField(max_length=100)
    budget_max = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = 'Preference'
        verbose_name_plural = 'Preferences'
        constraints = [
            models.UniqueConstraint(fields=['candidature', 'rang'], name='unique_preference_candidature_rang'),
        ]

    def clean(self):
        if self.rang is not None and self.rang < 1:
            raise ValidationError({'rang': 'Rank must be at least 1.'})
        if self.budget_max is not None and self.budget_max < Decimal('0'):
            raise ValidationError({'budget_max': 'Maximum budget cannot be negative.'})

    def __str__(self):
        return f'Application #{self.candidature_id} - Rank {self.rang}'


class Document(models.Model):
    STATUT_CHOICES = [
        ('en_attente', 'Pending'),
        ('valide', 'Valid'),
        ('rejete', 'Rejected'),
    ]

    id_document = models.BigAutoField(primary_key=True)
    candidature = models.ForeignKey(Candidature, on_delete=models.CASCADE, related_name='documents')
    type_document = models.CharField(max_length=100)
    chemin_fichier = models.CharField(max_length=255)
    date_upload = models.DateTimeField()
    statut_verification = models.CharField(max_length=30, choices=STATUT_CHOICES, default='en_attente')

    class Meta:
        verbose_name = 'Document'
        verbose_name_plural = 'Documents'

    def __str__(self):
        return f'{self.type_document} (#{self.id_document})'


class Offre(models.Model):
    STATUT_CHOICES = [
        ('emise', 'Issued'),
        ('acceptee', 'Accepted'),
        ('refusee', 'Rejected'),
        ('expiree', 'Expired'),
    ]

    id_offre = models.BigAutoField(primary_key=True)
    candidature = models.ForeignKey(Candidature, on_delete=models.CASCADE, related_name='offres')
    unite_logement = models.ForeignKey(UniteLogement, on_delete=models.PROTECT, related_name='offres')
    date_offre = models.DateField()
    date_expiration = models.DateField()
    montant_estime = models.DecimalField(max_digits=10, decimal_places=2)
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='emise')

    class Meta:
        verbose_name = 'Offer'
        verbose_name_plural = 'Offers'

    def clean(self):
        if self.date_offre and self.date_expiration and self.date_expiration < self.date_offre:
            raise ValidationError({'date_expiration': "Expiration date must be on or after offer date."})
        if self.montant_estime is not None and self.montant_estime < Decimal('0'):
            raise ValidationError({'montant_estime': 'Estimated amount cannot be negative.'})

    def __str__(self):
        return f'Offer #{self.id_offre} - {self.unite_logement.numero}'


class Reservation(models.Model):
    STATUT_CHOICES = [
        ('en_attente', 'Pending'),
        ('confirmee', 'Confirmed'),
        ('annulee', 'Cancelled'),
        ('terminee', 'Completed'),
    ]

    id_reservation = models.BigAutoField(primary_key=True)
    offre = models.OneToOneField(Offre, on_delete=models.SET_NULL, null=True, blank=True, related_name='reservation')
    unite_logement = models.ForeignKey(UniteLogement, on_delete=models.PROTECT, related_name='reservations')
    date_reservation = models.DateField()
    date_arrivee = models.DateField()
    date_depart = models.DateField()
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='en_attente')

    class Meta:
        verbose_name = 'Reservation'
        verbose_name_plural = 'Reservations'

    def clean(self):
        if self.date_arrivee and self.date_depart and self.date_depart <= self.date_arrivee:
            raise ValidationError({'date_depart': "Departure date must be strictly after arrival date."})
        if self.statut == 'confirmee' and self.unite_logement_id and self.date_arrivee and self.date_depart:
            conflits = Reservation.objects.filter(
                unite_logement_id=self.unite_logement_id,
                statut='confirmee',
                date_arrivee__lt=self.date_depart,
                date_depart__gt=self.date_arrivee,
            )
            if self.pk:
                conflits = conflits.exclude(pk=self.pk)
            if conflits.exists():
                raise ValidationError('A confirmed reservation already overlaps this period for this unit.')
            indispos = PeriodeIndisponibilite.objects.filter(unite_logement_id=self.unite_logement_id)
            for periode in indispos:
                if reservation_overlaps_indisponibilite(self.date_arrivee, self.date_depart, periode.date_debut, periode.date_fin):
                    raise ValidationError("This period overlaps an unavailability period for this unit.")

    def __str__(self):
        return f'Reservation #{self.id_reservation} - {self.unite_logement.numero}'


class Contrat(models.Model):
    STATUT_CHOICES = [
        ('brouillon', 'Draft'),
        ('envoye', 'Sent'),
        ('accepte', 'Accepted'),
        ('actif', 'Active'),
        ('resilie', 'Terminated'),
        ('termine', 'Completed'),
    ]

    PERIODICITE_CHOICES = [
        ('hebdomadaire', 'Weekly'),
        ('mensuel', 'Monthly'),
        ('trimestriel', 'Quarterly'),
        ('semestriel', 'Semi-annual'),
        ('annuel', 'Annual'),
    ]

    id_contrat = models.BigAutoField(primary_key=True)
    reservation = models.OneToOneField(Reservation, on_delete=models.SET_NULL, null=True, blank=True, related_name='contrat')
    occupants = models.ManyToManyField(Etudiant, related_name='contrats')
    date_creation = models.DateField()
    date_envoi = models.DateField(null=True, blank=True)
    date_acceptation = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='brouillon')
    loyer = models.DecimalField(max_digits=10, decimal_places=2)
    periodicite = models.CharField(max_length=30, choices=PERIODICITE_CHOICES, default='mensuel')

    class Meta:
        verbose_name = 'Contract'
        verbose_name_plural = 'Contracts'

    def clean(self):
        if self.version is not None and self.version < 1:
            raise ValidationError({'version': 'Version must be at least 1.'})
        if self.loyer is not None and self.loyer <= Decimal('0'):
            raise ValidationError({'loyer': 'Rent must be strictly positive.'})
        if self.date_creation and self.date_envoi and self.date_envoi < self.date_creation:
            raise ValidationError({'date_envoi': "Sent date must be on or after creation date."})
        if self.date_envoi and self.date_acceptation and self.date_acceptation < self.date_envoi:
            raise ValidationError({'date_acceptation': "Acceptance date must be on or after sent date."})

    def __str__(self):
        return f'Contract #{self.id_contrat} (v{self.version})'


class Inspection(models.Model):
    TYPE_CHOICES = [
        ('entree', 'Check-in inspection'),
        ('sortie', 'Check-out inspection'),
        ('intermediaire', 'Mid-stay inspection'),
    ]

    id_inspection = models.BigAutoField(primary_key=True)
    contrat = models.ForeignKey(Contrat, on_delete=models.CASCADE, related_name='inspections')
    date_inspection = models.DateField()
    type_inspection = models.CharField(max_length=30, choices=TYPE_CHOICES)
    observations = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Inspection'
        verbose_name_plural = 'Inspections'

    def __str__(self):
        return f'Inspection #{self.id_inspection} ({self.type_inspection})'


class ElementInventaire(models.Model):
    id_element = models.BigAutoField(primary_key=True)
    inspection = models.ForeignKey(Inspection, on_delete=models.CASCADE, related_name='elements')
    nom = models.CharField(max_length=120)
    etat = models.CharField(max_length=50)
    commentaire = models.TextField(blank=True)

    class Meta:
        verbose_name = "Inventory Item"
        verbose_name_plural = "Inventory Items"

    def __str__(self):
        return f'{self.nom} ({self.etat})'


class VerificationLocation(models.Model):
    id_verification = models.BigAutoField(primary_key=True)
    etudiant = models.ForeignKey(Etudiant, on_delete=models.CASCADE, related_name='verifications_location')
    date_verification = models.DateField()
    methode = models.CharField(max_length=100)
    resultat = models.CharField(max_length=100)

    class Meta:
        verbose_name = 'Right-to-Rent Verification'
        verbose_name_plural = 'Right-to-Rent Verifications'

    def __str__(self):
        return f'Verification #{self.id_verification} - {self.etudiant}'


class Echeance(models.Model):
    STATUT_CHOICES = [
        ('a_payer', 'Due'),
        ('facturee', 'Invoiced'),
        ('payee', 'Paid'),
        ('en_retard', 'Overdue'),
        ('annulee', 'Cancelled'),
    ]

    id_echeance = models.BigAutoField(primary_key=True)
    contrat = models.ForeignKey(Contrat, on_delete=models.CASCADE, related_name='echeances')
    montant_du = models.DecimalField(max_digits=10, decimal_places=2)
    date_limite = models.DateField()
    periode_couverte = models.CharField(max_length=100)
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='a_payer')

    class Meta:
        verbose_name = 'Installment'
        verbose_name_plural = 'Installments'

    def clean(self):
        if self.montant_du is not None and self.montant_du <= Decimal('0'):
            raise ValidationError({'montant_du': "Amount due must be strictly positive."})

    def __str__(self):
        return f'Installment #{self.id_echeance} - {self.periode_couverte}'


class Facture(models.Model):
    STATUT_CHOICES = [
        ('emise', 'Issued'),
        ('partiellement_payee', 'Partially paid'),
        ('payee', 'Paid'),
        ('annulee', 'Cancelled'),
    ]

    id_facture = models.BigAutoField(primary_key=True)
    echeance = models.OneToOneField(Echeance, on_delete=models.PROTECT, null=True, blank=True, related_name='facture')
    date_emission = models.DateField()
    montant_total = models.DecimalField(max_digits=10, decimal_places=2)
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='emise')

    class Meta:
        verbose_name = 'Invoice'
        verbose_name_plural = 'Invoices'

    def clean(self):
        if self.montant_total is not None and self.montant_total <= Decimal('0'):
            raise ValidationError({'montant_total': 'Total amount must be strictly positive.'})

    def __str__(self):
        return f'Invoice #{self.id_facture} ({self.montant_total})'


class Paiement(models.Model):
    STATUT_CHOICES = [
        ('en_attente', 'Pending'),
        ('recu', 'Received'),
        ('rejete', 'Rejected'),
        ('rembourse', 'Refunded'),
    ]

    id_paiement = models.BigAutoField(primary_key=True)
    factures = models.ManyToManyField(Facture, through='ReglementFacture', related_name='paiements')
    date_paiement = models.DateField()
    montant = models.DecimalField(max_digits=10, decimal_places=2)
    methode = models.CharField(max_length=50)
    reference = models.CharField(max_length=100, unique=True)
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='recu')

    class Meta:
        verbose_name = 'Payment'
        verbose_name_plural = 'Payments'

    def clean(self):
        if self.montant is not None and self.montant <= Decimal('0'):
            raise ValidationError({'montant': 'Payment amount must be strictly positive.'})

    def __str__(self):
        return f'Payment {self.reference} ({self.montant})'


class ReglementFacture(models.Model):
    paiement = models.ForeignKey(Paiement, on_delete=models.CASCADE, related_name='reglements')
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name='reglements')
    montant_affecte = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = 'Invoice Allocation'
        verbose_name_plural = 'Invoice Allocations'
        constraints = [
            models.UniqueConstraint(fields=['paiement', 'facture'], name='unique_reglement_paiement_facture'),
            models.CheckConstraint(condition=Q(montant_affecte__gt=0), name='reglement_montant_affecte_pos'),
        ]

    def clean(self):
        if self.montant_affecte is None or self.montant_affecte <= Decimal('0'):
            raise ValidationError({'montant_affecte': 'Allocated amount must be strictly positive.'})
        if self.paiement_id:
            qs_p = ReglementFacture.objects.filter(paiement_id=self.paiement_id)
            if self.pk:
                qs_p = qs_p.exclude(pk=self.pk)
            deja_affecte_p = qs_p.aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0')
            if deja_affecte_p + self.montant_affecte > self.paiement.montant:
                raise ValidationError({'montant_affecte': 'Total allocated exceeds the payment amount.'})
        if self.facture_id:
            qs_f = ReglementFacture.objects.filter(facture_id=self.facture_id)
            if self.pk:
                qs_f = qs_f.exclude(pk=self.pk)
            deja_affecte_f = qs_f.aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0')
            if deja_affecte_f + self.montant_affecte > self.facture.montant_total:
                raise ValidationError({'montant_affecte': 'Total allocated exceeds the invoice total.'})

    def __str__(self):
        return f'Payment #{self.paiement_id} -> Invoice #{self.facture_id}: {self.montant_affecte}'


class Caution(models.Model):
    STATUT_CHOICES = [
        ('detenue', 'Held'),
        ('partiellement_remboursee', 'Partially refunded'),
        ('soldee', 'Settled'),
    ]

    id_caution = models.BigAutoField(primary_key=True)
    contrat = models.OneToOneField(Contrat, on_delete=models.CASCADE, null=True, blank=True, related_name='caution')
    montant_initial = models.DecimalField(max_digits=10, decimal_places=2)
    date_reception = models.DateField()
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='detenue')

    class Meta:
        verbose_name = 'Deposit'
        verbose_name_plural = 'Deposits'

    def clean(self):
        if self.montant_initial is not None and self.montant_initial <= Decimal('0'):
            raise ValidationError({'montant_initial': 'Initial amount must be strictly positive.'})

    def __str__(self):
        return f'Deposit #{self.id_caution} ({self.montant_initial})'


class Deduction(models.Model):
    id_deduction = models.BigAutoField(primary_key=True)
    caution = models.ForeignKey(Caution, on_delete=models.CASCADE, related_name='deductions')
    montant = models.DecimalField(max_digits=10, decimal_places=2)
    motif = models.CharField(max_length=255)
    date_deduction = models.DateField()

    class Meta:
        verbose_name = 'Deduction'
        verbose_name_plural = 'Deductions'

    def clean(self):
        if self.montant is None or self.montant <= Decimal('0'):
            raise ValidationError({'montant': 'Deduction amount must be strictly positive.'})
        if self.caution_id:
            qs_d = Deduction.objects.filter(caution_id=self.caution_id)
            if self.pk:
                qs_d = qs_d.exclude(pk=self.pk)
            total_ded = qs_d.aggregate(total=Sum('montant'))['total'] or Decimal('0')
            total_remb = Remboursement.objects.filter(caution_id=self.caution_id).aggregate(total=Sum('montant'))['total'] or Decimal('0')
            if total_ded + total_remb + self.montant > self.caution.montant_initial:
                raise ValidationError({'montant': 'Total deductions and refunds exceed the initial deposit amount.'})

    def __str__(self):
        return f'Deduction #{self.id_deduction} ({self.montant})'


class Remboursement(models.Model):
    id_remboursement = models.BigAutoField(primary_key=True)
    caution = models.ForeignKey(Caution, on_delete=models.CASCADE, related_name='remboursements')
    montant = models.DecimalField(max_digits=10, decimal_places=2)
    date_remboursement = models.DateField()
    reference = models.CharField(max_length=100, unique=True)

    class Meta:
        verbose_name = 'Refund'
        verbose_name_plural = 'Refunds'

    def clean(self):
        if self.montant is None or self.montant <= Decimal('0'):
            raise ValidationError({'montant': 'Refund amount must be strictly positive.'})
        if self.caution_id:
            total_ded = Deduction.objects.filter(caution_id=self.caution_id).aggregate(total=Sum('montant'))['total'] or Decimal('0')
            qs_r = Remboursement.objects.filter(caution_id=self.caution_id)
            if self.pk:
                qs_r = qs_r.exclude(pk=self.pk)
            total_remb = qs_r.aggregate(total=Sum('montant'))['total'] or Decimal('0')
            if total_ded + total_remb + self.montant > self.caution.montant_initial:
                raise ValidationError({'montant': 'Total deductions and refunds exceed the initial deposit amount.'})

    def __str__(self):
        return f'Refund {self.reference} ({self.montant})'


class CategorieIncident(models.Model):
    id_categorie = models.BigAutoField(primary_key=True)
    libelle = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name = "Incident Category"
        verbose_name_plural = "Incident Categories"

    def __str__(self):
        return self.libelle


class DemandeMaintenance(models.Model):
    URGENCE_CHOICES = [
        ('basse', 'Low'),
        ('normale', 'Normal'),
        ('haute', 'High'),
        ('critique', 'Critical'),
    ]

    STATUT_CHOICES = [
        ('ouverte', 'Open'),
        ('en_cours', 'In progress'),
        ('resolue', 'Resolved'),
        ('fermee', 'Closed'),
    ]

    id_demande = models.BigAutoField(primary_key=True)
    etudiant = models.ForeignKey(Etudiant, on_delete=models.CASCADE, related_name='demandes_maintenance')
    categorie = models.ForeignKey(CategorieIncident, on_delete=models.PROTECT, related_name='demandes')
    unite_logement = models.ForeignKey(UniteLogement, on_delete=models.SET_NULL, null=True, blank=True, related_name='demandes_maintenance')
    date_creation = models.DateTimeField()
    description = models.TextField()
    urgence = models.CharField(max_length=30, choices=URGENCE_CHOICES, default='normale')
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='ouverte')
    date_resolution = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Maintenance Request'
        verbose_name_plural = 'Maintenance Requests'

    def clean(self):
        if self.date_creation and self.date_resolution and self.date_resolution < self.date_creation:
            raise ValidationError({'date_resolution': 'Resolution date must be on or after creation date.'})

    def __str__(self):
        return f'Request #{self.id_demande} ({self.statut})'


class Technicien(models.Model):
    id_technicien = models.BigAutoField(primary_key=True)
    nom = models.CharField(max_length=100)
    prenom = models.CharField(max_length=100)
    telephone = models.CharField(max_length=30)
    email = models.EmailField(unique=True)

    class Meta:
        verbose_name = 'Technician'
        verbose_name_plural = 'Technicians'

    def __str__(self):
        return f'{self.prenom} {self.nom}'


class Intervention(models.Model):
    id_intervention = models.BigAutoField(primary_key=True)
    demande = models.ForeignKey(DemandeMaintenance, on_delete=models.CASCADE, related_name='interventions')
    technicien = models.ForeignKey(Technicien, on_delete=models.SET_NULL, null=True, blank=True, related_name='interventions')
    date_intervention = models.DateTimeField()
    diagnostic = models.TextField(blank=True)
    travail_effectue = models.TextField(blank=True)
    duree = models.PositiveIntegerField(default=0)
    observations = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Intervention'
        verbose_name_plural = 'Interventions'

    def __str__(self):
        return f'Intervention #{self.id_intervention} - Request #{self.demande_id}'


class Reclamation(models.Model):
    STATUT_CHOICES = [
        ('ouverte', 'Open'),
        ('en_cours', 'In progress'),
        ('resolue', 'Resolved'),
        ('rejetee', 'Rejected'),
    ]

    id_reclamation = models.BigAutoField(primary_key=True)
    etudiant = models.ForeignKey(Etudiant, on_delete=models.CASCADE, related_name='reclamations')
    date_creation = models.DateTimeField()
    objet = models.CharField(max_length=150)
    description = models.TextField()
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='ouverte')
    reponse = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Complaint'
        verbose_name_plural = 'Complaints'

    def __str__(self):
        return f'Complaint #{self.id_reclamation} - {self.objet}'


class Role(models.Model):
    id_role = models.BigAutoField(primary_key=True)
    nom_role = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Role'
        verbose_name_plural = 'Roles'

    def __str__(self):
        return self.nom_role


class Utilisateur(models.Model):
    STATUT_CHOICES = [
        ('actif', 'Active'),
        ('inactif', 'Inactive'),
        ('suspendu', 'Suspended'),
    ]

    id_utilisateur = models.BigAutoField(primary_key=True)
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name='utilisateurs')
    email = models.EmailField(unique=True)
    mot_de_passe = models.CharField(max_length=255)
    date_creation = models.DateTimeField()
    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, default='actif')

    class Meta:
        verbose_name = 'User Account'
        verbose_name_plural = 'User Accounts'

    def set_password(self, raw_password):
        self.mot_de_passe = make_password(raw_password)

    def check_password(self, raw_password):
        return django_check_password(raw_password, self.mot_de_passe)

    def __str__(self):
        return self.email


class Personnel(models.Model):
    id_personnel = models.BigAutoField(primary_key=True)
    utilisateur = models.OneToOneField(Utilisateur, on_delete=models.SET_NULL, null=True, blank=True, related_name='personnel')
    technicien = models.OneToOneField(Technicien, on_delete=models.SET_NULL, null=True, blank=True, related_name='personnel')
    nom = models.CharField(max_length=100)
    prenom = models.CharField(max_length=100)
    telephone = models.CharField(max_length=30)
    email = models.EmailField(unique=True)
    fonction = models.CharField(max_length=100)

    class Meta:
        verbose_name = 'Staff Member'
        verbose_name_plural = 'Staff Members'

    def __str__(self):
        return f'{self.prenom} {self.nom} ({self.fonction})'
