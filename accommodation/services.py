from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Sum
from django.utils import timezone

from .models import (
    Batiment,
    Candidature,
    CategorieIncident,
    Caution,
    ContactUrgence,
    Contrat,
    Deduction,
    DemandeMaintenance,
    Document,
    Echeance,
    ElementInventaire,
    Equipement,
    Etage,
    Etudiant,
    Facture,
    Garant,
    HistoriqueStatut,
    Inspection,
    Intervention,
    Offre,
    Paiement,
    PeriodeIndisponibilite,
    Personnel,
    Preference,
    Reclamation,
    ReglementFacture,
    Remboursement,
    Reservation,
    Residence,
    Role,
    Tarif,
    Technicien,
    TypeLogement,
    UniteLogement,
    Universite,
    Utilisateur,
    VerificationLocation,
)
from .tools import add_months, normalize_text, reservation_overlaps_indisponibilite


class ConflitMetierError(ValidationError):
    pass


def _is_unique_validation_error(exc):
    error_dict = getattr(exc, 'error_dict', None)
    if error_dict:
        for err_list in error_dict.values():
            for err in err_list:
                if getattr(err, 'code', None) in ('unique', 'unique_together'):
                    return True
    error_list = getattr(exc, 'error_list', None)
    if error_list:
        for err in error_list:
            if getattr(err, 'code', None) in ('unique', 'unique_together'):
                return True
    return False


def _save_instance(instance, conflict_message='A conflicting record already exists.'):
    try:
        instance.full_clean()
    except ValidationError as exc:
        if _is_unique_validation_error(exc):
            raise ConflitMetierError(conflict_message) from exc
        raise
    try:
        instance.save()
    except IntegrityError as exc:
        raise ConflitMetierError(conflict_message) from exc
    return instance


@transaction.atomic
def creer_residence(nom, adresse, borough, postcode, telephone, email, statut='active'):
    residence = Residence(
        nom=normalize_text(nom),
        adresse=normalize_text(adresse),
        borough=normalize_text(borough),
        postcode=normalize_text(postcode),
        telephone=normalize_text(telephone),
        email=normalize_text(email).lower(),
        statut=statut,
    )
    return _save_instance(residence)


@transaction.atomic
def creer_batiment(residence, nom, adresse):
    batiment = Batiment(
        residence=residence,
        nom=normalize_text(nom),
        adresse=normalize_text(adresse),
    )
    return _save_instance(batiment)


@transaction.atomic
def creer_etage(batiment, numero):
    etage = Etage(batiment=batiment, numero=numero)
    return _save_instance(etage)


@transaction.atomic
def creer_type_logement(libelle, capacite_max):
    type_logement = TypeLogement(
        libelle=normalize_text(libelle),
        capacite_max=capacite_max,
    )
    return _save_instance(type_logement, 'An accommodation type with this label already exists.')


@transaction.atomic
def creer_equipement(nom, description=''):
    equipement = Equipement(
        nom=normalize_text(nom),
        description=normalize_text(description),
    )
    return _save_instance(equipement, 'An amenity with this name already exists.')


@transaction.atomic
def creer_unite_logement(
    etage,
    type_logement,
    numero,
    capacite,
    superficie,
    salle_bain_privee=False,
    mobilier='',
    accessibilite=False,
    description='',
    statut='disponible',
    equipements=None,
):
    unite = UniteLogement(
        etage=etage,
        type_logement=type_logement,
        numero=normalize_text(numero),
        capacite=capacite,
        superficie=superficie,
        salle_bain_privee=bool(salle_bain_privee),
        mobilier=normalize_text(mobilier),
        accessibilite=bool(accessibilite),
        description=normalize_text(description),
        statut=statut,
    )
    _save_instance(unite)
    if equipements is not None:
        unite.equipements.set(equipements)
    return unite


@transaction.atomic
def creer_tarif(residence, montant, date_debut, periodicite='mensuel', date_fin=None, charges_incluses=False):
    tarif = Tarif(
        residence=residence,
        montant=montant,
        periodicite=periodicite,
        date_debut=date_debut,
        date_fin=date_fin,
        charges_incluses=bool(charges_incluses),
    )
    return _save_instance(tarif)


@transaction.atomic
def creer_periode_indisponibilite(unite_logement, date_debut, date_fin, motif):
    periode = PeriodeIndisponibilite(
        unite_logement=unite_logement,
        date_debut=date_debut,
        date_fin=date_fin,
        motif=normalize_text(motif),
    )
    return _save_instance(periode)


@transaction.atomic
def changer_statut_unite(unite, nouveau_statut, date_changement=None):
    statuts_valides = {choice[0] for choice in UniteLogement.STATUT_CHOICES}
    if nouveau_statut not in statuts_valides:
        raise ValidationError({'statut': f'Invalid status: {nouveau_statut}.'})
    ancien_statut = unite.statut
    horodatage = date_changement or timezone.now()
    unite.statut = nouveau_statut
    unite.full_clean()
    unite.save(update_fields=['statut'])
    historique = HistoriqueStatut(
        unite_logement=unite,
        ancien_statut=ancien_statut,
        nouveau_statut=nouveau_statut,
        date_changement=horodatage,
    )
    return _save_instance(historique)


@transaction.atomic
def creer_universite(nom, adresse, site_web=''):
    universite = Universite(
        nom=normalize_text(nom),
        adresse=normalize_text(adresse),
        site_web=normalize_text(site_web),
    )
    return _save_instance(universite, 'A university with this name already exists.')


@transaction.atomic
def creer_etudiant(
    nom,
    prenom,
    email,
    telephone,
    adresse,
    numero_etudiant,
    formation,
    niveau_etude,
    date_debut_formation,
    universite=None,
):
    etudiant = Etudiant(
        universite=universite,
        nom=normalize_text(nom),
        prenom=normalize_text(prenom),
        email=normalize_text(email).lower(),
        telephone=normalize_text(telephone),
        adresse=normalize_text(adresse),
        numero_etudiant=normalize_text(numero_etudiant),
        formation=normalize_text(formation),
        niveau_etude=normalize_text(niveau_etude),
        date_debut_formation=date_debut_formation,
    )
    return _save_instance(etudiant, 'A student with this email or student number already exists.')


@transaction.atomic
def creer_contact_urgence(etudiant, nom, prenom, telephone, relation):
    contact = ContactUrgence(
        etudiant=etudiant,
        nom=normalize_text(nom),
        prenom=normalize_text(prenom),
        telephone=normalize_text(telephone),
        relation=normalize_text(relation),
    )
    return _save_instance(contact)


@transaction.atomic
def creer_garant(nom, prenom, relation, adresse, telephone, email, statut_verification='en_attente'):
    garant = Garant(
        nom=normalize_text(nom),
        prenom=normalize_text(prenom),
        relation=normalize_text(relation),
        adresse=normalize_text(adresse),
        telephone=normalize_text(telephone),
        email=normalize_text(email).lower(),
        statut_verification=statut_verification,
    )
    return _save_instance(garant)


@transaction.atomic
def creer_candidature(
    etudiant,
    date_arrivee,
    duree_souhaitee,
    budget,
    date_soumission=None,
    garants=None,
    statut='soumise',
    date_decision=None,
    motif_refus='',
):
    candidature = Candidature(
        etudiant=etudiant,
        date_soumission=date_soumission or timezone.localdate(),
        date_arrivee=date_arrivee,
        duree_souhaitee=duree_souhaitee,
        budget=budget,
        statut=statut,
        date_decision=date_decision,
        motif_refus=normalize_text(motif_refus),
    )
    _save_instance(candidature)
    if garants:
        candidature.garants.set(garants)
    return candidature


@transaction.atomic
def ajouter_preference(candidature, rang, borough_souhaite, budget_max, type_logement=None):
    preference = Preference(
        candidature=candidature,
        type_logement=type_logement,
        rang=rang,
        borough_souhaite=normalize_text(borough_souhaite),
        budget_max=budget_max,
    )
    return _save_instance(preference, 'A preference already exists for this rank on this application.')


@transaction.atomic
def creer_document(candidature, type_document, chemin_fichier, date_upload=None, statut_verification='en_attente'):
    document = Document(
        candidature=candidature,
        type_document=normalize_text(type_document),
        chemin_fichier=normalize_text(chemin_fichier),
        date_upload=date_upload or timezone.now(),
        statut_verification=statut_verification,
    )
    return _save_instance(document)


@transaction.atomic
def creer_offre(candidature, unite_logement, date_expiration, montant_estime, date_offre=None):
    offre = Offre(
        candidature=candidature,
        unite_logement=unite_logement,
        date_offre=date_offre or timezone.localdate(),
        date_expiration=date_expiration,
        montant_estime=montant_estime,
        statut='emise',
    )
    return _save_instance(offre)


def _verifier_disponibilite_unite(unite, date_arrivee, date_depart, exclude_reservation_id=None):
    conflits = Reservation.objects.filter(
        unite_logement=unite,
        statut='confirmee',
        date_arrivee__lt=date_depart,
        date_depart__gt=date_arrivee,
    )
    if exclude_reservation_id is not None:
        conflits = conflits.exclude(pk=exclude_reservation_id)
    if conflits.exists():
        raise ConflitMetierError("A confirmed reservation already overlaps this period for this unit.")
    for periode in PeriodeIndisponibilite.objects.filter(unite_logement=unite):
        if reservation_overlaps_indisponibilite(date_arrivee, date_depart, periode.date_debut, periode.date_fin):
            raise ConflitMetierError("This period overlaps an unavailability period for this unit.")


@transaction.atomic
def creer_reservation(
    unite_logement,
    date_arrivee,
    date_depart,
    offre=None,
    date_reservation=None,
    statut='en_attente',
):
    if offre is not None and Reservation.objects.filter(offre=offre).exists():
        raise ConflitMetierError("A reservation already exists for this offer.")
    unite = UniteLogement.objects.select_for_update().get(pk=unite_logement.pk)
    if statut == 'confirmee':
        _verifier_disponibilite_unite(unite, date_arrivee, date_depart)
    reservation = Reservation(
        offre=offre,
        unite_logement=unite,
        date_reservation=date_reservation or timezone.localdate(),
        date_arrivee=date_arrivee,
        date_depart=date_depart,
        statut=statut,
    )
    return _save_instance(reservation, "A reservation already exists for this offer.")


@transaction.atomic
def accepter_offre_et_reserver(offre, date_arrivee, date_depart, date_reservation=None):
    date_res = date_reservation or timezone.localdate()
    if offre.statut != 'emise':
        raise ConflitMetierError("Only an issued offer can be accepted.")
    if date_res > offre.date_expiration:
        offre.statut = 'expiree'
        offre.save(update_fields=['statut'])
        raise ConflitMetierError("This offer has expired.")
    if Reservation.objects.filter(offre=offre).exists():
        raise ConflitMetierError("A reservation already exists for this offer.")
    unite = UniteLogement.objects.select_for_update().get(pk=offre.unite_logement_id)
    _verifier_disponibilite_unite(unite, date_arrivee, date_depart)
    reservation = Reservation(
        offre=offre,
        unite_logement=unite,
        date_reservation=date_res,
        date_arrivee=date_arrivee,
        date_depart=date_depart,
        statut='confirmee',
    )
    _save_instance(reservation, "A reservation already exists for this offer.")
    offre.statut = 'acceptee'
    offre.save(update_fields=['statut'])
    if unite.statut != 'reservee':
        changer_statut_unite(unite, 'reservee')
    return reservation


@transaction.atomic
def creer_contrat_depuis_reservation(reservation, loyer, periodicite='mensuel', date_creation=None):
    if reservation.statut != 'confirmee':
        raise ValidationError("A contract can only be created from a confirmed reservation.")
    if Contrat.objects.filter(reservation=reservation).exists():
        raise ConflitMetierError("A contract already exists for this reservation.")
    contrat = Contrat(
        reservation=reservation,
        date_creation=date_creation or timezone.localdate(),
        version=1,
        statut='brouillon',
        loyer=loyer,
        periodicite=periodicite,
    )
    _save_instance(contrat, "A contract already exists for this reservation.")
    if reservation.offre_id and reservation.offre.candidature_id:
        ajouter_occupant_contrat(contrat, reservation.offre.candidature.etudiant)
    return contrat


@transaction.atomic
def creer_contrat(
    loyer,
    periodicite='mensuel',
    reservation=None,
    date_creation=None,
    date_envoi=None,
    date_acceptation=None,
    version=1,
    statut='brouillon',
    occupants=None,
):
    if reservation is not None:
        if reservation.statut != 'confirmee':
            raise ValidationError("A contract can only be created from a confirmed reservation.")
        if Contrat.objects.filter(reservation=reservation).exists():
            raise ConflitMetierError("A contract already exists for this reservation.")
    contrat = Contrat(
        reservation=reservation,
        date_creation=date_creation or timezone.localdate(),
        date_envoi=date_envoi,
        date_acceptation=date_acceptation,
        version=version,
        statut=statut,
        loyer=loyer,
        periodicite=periodicite,
    )
    _save_instance(contrat, "A contract already exists for this reservation.")
    if reservation is not None and reservation.offre_id and reservation.offre.candidature_id:
        ajouter_occupant_contrat(contrat, reservation.offre.candidature.etudiant)
    if occupants:
        for etudiant in occupants:
            ajouter_occupant_contrat(contrat, etudiant)
    return contrat


@transaction.atomic
def ajouter_occupant_contrat(contrat, etudiant):
    if contrat.occupants.filter(pk=etudiant.pk).exists():
        return contrat
    if contrat.reservation_id:
        capacite = contrat.reservation.unite_logement.capacite
        if contrat.occupants.count() >= capacite:
            raise ValidationError("Maximum capacity for this housing unit has been reached.")
    contrat.occupants.add(etudiant)
    return contrat


@transaction.atomic
def creer_element_inventaire(inspection, nom, etat, commentaire=''):
    element = ElementInventaire(
        inspection=inspection,
        nom=normalize_text(nom),
        etat=normalize_text(etat),
        commentaire=normalize_text(commentaire),
    )
    return _save_instance(element)


@transaction.atomic
def creer_inspection(contrat, type_inspection, date_inspection=None, observations='', elements=None):
    inspection = Inspection(
        contrat=contrat,
        date_inspection=date_inspection or timezone.localdate(),
        type_inspection=type_inspection,
        observations=normalize_text(observations),
    )
    _save_instance(inspection)
    if elements:
        for item in elements:
            creer_element_inventaire(
                inspection=inspection,
                nom=item['nom'],
                etat=item['etat'],
                commentaire=item.get('commentaire', ''),
            )
    return inspection


@transaction.atomic
def creer_verification_location(etudiant, methode, resultat, date_verification=None):
    verification = VerificationLocation(
        etudiant=etudiant,
        date_verification=date_verification or timezone.localdate(),
        methode=normalize_text(methode),
        resultat=normalize_text(resultat),
    )
    return _save_instance(verification)


def _date_echeance_suivante(base_date, index, periodicite):
    if periodicite == 'hebdomadaire':
        return base_date + timedelta(weeks=index)
    if periodicite == 'mensuel':
        return add_months(base_date, index)
    if periodicite == 'trimestriel':
        return add_months(base_date, index * 3)
    if periodicite == 'semestriel':
        return add_months(base_date, index * 6)
    if periodicite == 'annuel':
        return add_months(base_date, index * 12)
    raise ValidationError({'periodicite': f'Invalid billing period: {periodicite}.'})


@transaction.atomic
def creer_echeance(contrat, montant_du, date_limite, periode_couverte, statut='a_payer'):
    echeance = Echeance(
        contrat=contrat,
        montant_du=montant_du,
        date_limite=date_limite,
        periode_couverte=normalize_text(periode_couverte),
        statut=statut,
    )
    return _save_instance(echeance)


@transaction.atomic
def generer_echeances(contrat, nombre_echeances, premiere_date_limite, montant_du=None):
    if nombre_echeances < 1:
        raise ValidationError("Number of installments must be at least 1.")
    montant = montant_du if montant_du is not None else contrat.loyer
    echeances = []
    for index in range(nombre_echeances):
        date_limite = _date_echeance_suivante(premiere_date_limite, index, contrat.periodicite)
        periode_couverte = f'{contrat.periodicite} {date_limite.isoformat()}'
        echeances.append(creer_echeance(contrat, montant, date_limite, periode_couverte, statut='a_payer'))
    return echeances


@transaction.atomic
def facturer_echeance(echeance, date_emission=None):
    if Facture.objects.filter(echeance=echeance).exists():
        raise ConflitMetierError("An invoice already exists for this installment.")
    facture = Facture(
        echeance=echeance,
        date_emission=date_emission or timezone.localdate(),
        montant_total=echeance.montant_du,
        statut='emise',
    )
    _save_instance(facture, "An invoice already exists for this installment.")
    echeance.statut = 'facturee'
    echeance.save(update_fields=['statut'])
    return facture


@transaction.atomic
def creer_facture(montant_total=None, echeance=None, date_emission=None, statut='emise'):
    if echeance is not None:
        return facturer_echeance(echeance, date_emission=date_emission)
    facture = Facture(
        echeance=None,
        date_emission=date_emission or timezone.localdate(),
        montant_total=montant_total,
        statut=statut,
    )
    return _save_instance(facture)


@transaction.atomic
def creer_paiement(montant, methode, reference, date_paiement=None, statut='recu'):
    paiement = Paiement(
        date_paiement=date_paiement or timezone.localdate(),
        montant=montant,
        methode=normalize_text(methode),
        reference=normalize_text(reference),
        statut=statut,
    )
    return _save_instance(paiement, 'A payment with this reference already exists.')


def _mettre_a_jour_statut_facture(facture):
    total_facture = facture.reglements.aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0')
    if total_facture >= facture.montant_total:
        facture.statut = 'payee'
        if facture.echeance_id:
            facture.echeance.statut = 'payee'
            facture.echeance.save(update_fields=['statut'])
    elif total_facture > Decimal('0'):
        facture.statut = 'partiellement_payee'
        if facture.echeance_id and facture.echeance.statut == 'payee':
            facture.echeance.statut = 'facturee'
            facture.echeance.save(update_fields=['statut'])
    else:
        facture.statut = 'emise'
        if facture.echeance_id and facture.echeance.statut == 'payee':
            facture.echeance.statut = 'facturee'
            facture.echeance.save(update_fields=['statut'])
    facture.save(update_fields=['statut'])


@transaction.atomic
def affecter_paiement_facture(paiement, facture, montant_affecte):
    if ReglementFacture.objects.filter(paiement=paiement, facture=facture).exists():
        raise ConflitMetierError("This payment is already allocated to this invoice.")
    reglement = ReglementFacture(
        paiement=paiement,
        facture=facture,
        montant_affecte=montant_affecte,
    )
    _save_instance(reglement, "This payment is already allocated to this invoice.")
    _mettre_a_jour_statut_facture(facture)
    return reglement


@transaction.atomic
def enregistrer_caution(contrat, montant_initial, date_reception=None):
    if Caution.objects.filter(contrat=contrat).exists():
        raise ConflitMetierError("A deposit already exists for this contract.")
    caution = Caution(
        contrat=contrat,
        montant_initial=montant_initial,
        date_reception=date_reception or timezone.localdate(),
        statut='detenue',
    )
    return _save_instance(caution, "A deposit already exists for this contract.")


@transaction.atomic
def creer_caution(montant_initial, contrat=None, date_reception=None):
    if contrat is not None:
        return enregistrer_caution(contrat, montant_initial, date_reception=date_reception)
    caution = Caution(
        contrat=None,
        montant_initial=montant_initial,
        date_reception=date_reception or timezone.localdate(),
        statut='detenue',
    )
    return _save_instance(caution)


def calculer_solde_caution(caution):
    total_ded = caution.deductions.aggregate(total=Sum('montant'))['total'] or Decimal('0')
    total_remb = caution.remboursements.aggregate(total=Sum('montant'))['total'] or Decimal('0')
    return caution.montant_initial - total_ded - total_remb


def _mettre_a_jour_statut_caution(caution):
    solde = calculer_solde_caution(caution)
    total_remb = caution.remboursements.aggregate(total=Sum('montant'))['total'] or Decimal('0')
    if solde <= Decimal('0'):
        caution.statut = 'soldee'
    elif total_remb > Decimal('0'):
        caution.statut = 'partiellement_remboursee'
    else:
        caution.statut = 'detenue'
    caution.save(update_fields=['statut'])


@transaction.atomic
def ajouter_deduction(caution, montant, motif, date_deduction=None):
    deduction = Deduction(
        caution=caution,
        montant=montant,
        motif=normalize_text(motif),
        date_deduction=date_deduction or timezone.localdate(),
    )
    _save_instance(deduction)
    _mettre_a_jour_statut_caution(caution)
    return deduction


@transaction.atomic
def enregistrer_remboursement(caution, montant, reference, date_remboursement=None):
    remboursement = Remboursement(
        caution=caution,
        montant=montant,
        date_remboursement=date_remboursement or timezone.localdate(),
        reference=normalize_text(reference),
    )
    _save_instance(remboursement, 'A refund with this reference already exists.')
    _mettre_a_jour_statut_caution(caution)
    return remboursement


@transaction.atomic
def creer_categorie_incident(libelle, description=''):
    categorie = CategorieIncident(
        libelle=normalize_text(libelle),
        description=normalize_text(description),
    )
    return _save_instance(categorie, "An incident category with this label already exists.")


@transaction.atomic
def creer_demande_maintenance(etudiant, categorie, description, unite_logement=None, urgence='normale', date_creation=None):
    demande = DemandeMaintenance(
        etudiant=etudiant,
        categorie=categorie,
        unite_logement=unite_logement,
        date_creation=date_creation or timezone.now(),
        description=normalize_text(description),
        urgence=urgence,
        statut='ouverte',
    )
    return _save_instance(demande)


@transaction.atomic
def creer_technicien(nom, prenom, telephone, email):
    technicien = Technicien(
        nom=normalize_text(nom),
        prenom=normalize_text(prenom),
        telephone=normalize_text(telephone),
        email=normalize_text(email).lower(),
    )
    return _save_instance(technicien, 'A technician with this email already exists.')


@transaction.atomic
def creer_intervention(
    demande,
    technicien=None,
    date_intervention=None,
    diagnostic='',
    travail_effectue='',
    duree=0,
    observations='',
    resoudre=False,
):
    horodatage = date_intervention or timezone.now()
    intervention = Intervention(
        demande=demande,
        technicien=technicien,
        date_intervention=horodatage,
        diagnostic=normalize_text(diagnostic),
        travail_effectue=normalize_text(travail_effectue),
        duree=duree,
        observations=normalize_text(observations),
    )
    _save_instance(intervention)
    if resoudre:
        demande.statut = 'resolue'
        demande.date_resolution = horodatage
        demande.full_clean()
        demande.save(update_fields=['statut', 'date_resolution'])
    elif demande.statut == 'ouverte':
        demande.statut = 'en_cours'
        demande.save(update_fields=['statut'])
    return intervention


@transaction.atomic
def creer_reclamation(etudiant, objet, description, date_creation=None, statut='ouverte', reponse=''):
    reclamation = Reclamation(
        etudiant=etudiant,
        date_creation=date_creation or timezone.now(),
        objet=normalize_text(objet),
        description=normalize_text(description),
        statut=statut,
        reponse=normalize_text(reponse),
    )
    return _save_instance(reclamation)


@transaction.atomic
def creer_role(nom_role, description=''):
    role = Role(
        nom_role=normalize_text(nom_role),
        description=normalize_text(description),
    )
    return _save_instance(role, 'A role with this name already exists.')


@transaction.atomic
def creer_utilisateur(role, email, mot_de_passe, date_creation=None, statut='actif'):
    if not mot_de_passe or not str(mot_de_passe).strip():
        raise ValidationError({'mot_de_passe': 'Password is required.'})
    utilisateur = Utilisateur(
        role=role,
        email=normalize_text(email).lower(),
        mot_de_passe=make_password(str(mot_de_passe)),
        date_creation=date_creation or timezone.now(),
        statut=statut,
    )
    return _save_instance(utilisateur, 'A user with this email already exists.')


@transaction.atomic
def creer_personnel(nom, prenom, telephone, email, fonction, utilisateur=None, technicien=None):
    personnel = Personnel(
        utilisateur=utilisateur,
        technicien=technicien,
        nom=normalize_text(nom),
        prenom=normalize_text(prenom),
        telephone=normalize_text(telephone),
        email=normalize_text(email).lower(),
        fonction=normalize_text(fonction),
    )
    return _save_instance(personnel, 'A staff member with this email, user account, or technician already exists.')


@transaction.atomic
def modifier_instance(instance, champs, conflict_message='A conflicting record already exists.'):
    if isinstance(instance, Utilisateur) and 'mot_de_passe' in champs:
        raw = champs['mot_de_passe']
        if not raw or not str(raw).strip():
            raise ValidationError({'mot_de_passe': 'Password is required.'})
        champs = dict(champs)
        champs['mot_de_passe'] = make_password(str(raw))
    ancien_statut = instance.statut if isinstance(instance, UniteLogement) and 'statut' in champs else None
    m2m_updates = {}
    for field_name, value in champs.items():
        if field_name == 'equipements' and isinstance(instance, UniteLogement):
            m2m_updates[field_name] = value
        elif field_name == 'garants' and isinstance(instance, Candidature):
            m2m_updates[field_name] = value
        elif isinstance(value, str):
            normalized = normalize_text(value)
            setattr(instance, field_name, normalized.lower() if field_name == 'email' else normalized)
        else:
            setattr(instance, field_name, value)
    if (
        isinstance(instance, Reservation)
        and instance.statut == 'confirmee'
        and instance.date_arrivee
        and instance.date_depart
        and instance.date_depart > instance.date_arrivee
    ):
        unite = UniteLogement.objects.select_for_update().get(pk=instance.unite_logement_id)
        _verifier_disponibilite_unite(unite, instance.date_arrivee, instance.date_depart, exclude_reservation_id=instance.pk)
    if isinstance(instance, Contrat) and instance.reservation_id and instance.reservation.statut != 'confirmee':
        raise ValidationError("A contract can only be created from a confirmed reservation.")
    _save_instance(instance, conflict_message)
    if isinstance(instance, UniteLogement) and 'capacite' in champs:
        for contrat in Contrat.objects.filter(reservation__unite_logement=instance):
            if contrat.occupants.count() > instance.capacite:
                raise ValidationError({'capacite': "Capacity cannot be lower than the occupant count of a linked contract."})
    if isinstance(instance, Caution):
        total_ded = instance.deductions.aggregate(total=Sum('montant'))['total'] or Decimal('0')
        total_remb = instance.remboursements.aggregate(total=Sum('montant'))['total'] or Decimal('0')
        if total_ded + total_remb > instance.montant_initial:
            raise ValidationError({'montant_initial': 'Initial amount cannot be lower than total deductions and refunds.'})
    if isinstance(instance, Paiement):
        total_aff = instance.reglements.aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0')
        if total_aff > instance.montant:
            raise ValidationError({'montant': 'Amount cannot be lower than the total already allocated.'})
    if isinstance(instance, Facture):
        total_aff = instance.reglements.aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0')
        if total_aff > instance.montant_total:
            raise ValidationError({'montant_total': 'Total amount cannot be lower than the total already paid.'})
    if isinstance(instance, (Deduction, Remboursement)):
        _mettre_a_jour_statut_caution(instance.caution)
    if isinstance(instance, ReglementFacture):
        _mettre_a_jour_statut_facture(instance.facture)
    if ancien_statut is not None and instance.statut != ancien_statut:
        _save_instance(
            HistoriqueStatut(
                unite_logement=instance,
                ancien_statut=ancien_statut,
                nouveau_statut=instance.statut,
                date_changement=timezone.now(),
            )
        )
    for field_name, value in m2m_updates.items():
        getattr(instance, field_name).set(value)
    return instance


@transaction.atomic
def supprimer_instance(instance):
    caution_a_maj = instance.caution if isinstance(instance, (Deduction, Remboursement)) else None
    facture_a_maj = instance.facture if isinstance(instance, ReglementFacture) else None
    try:
        instance.delete()
    except ProtectedError as exc:
        raise ConflitMetierError("Cannot delete this item because it is referenced by other records.") from exc
    if caution_a_maj is not None:
        _mettre_a_jour_statut_caution(caution_a_maj)
    if facture_a_maj is not None:
        _mettre_a_jour_statut_facture(facture_a_maj)


@transaction.atomic
def register_user(username, email, password, password_confirm):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.password_validation import validate_password
    from django.core.validators import validate_email

    User = get_user_model()
    clean_username = normalize_text(username)
    clean_email = normalize_text(email).lower()
    errors = {}
    if not clean_username:
        errors['username'] = 'Username is required.'
    elif ' ' in clean_username:
        errors['username'] = 'Username cannot contain spaces.'
    elif User.objects.filter(username__iexact=clean_username).exists():
        raise ConflitMetierError({'username': 'This username is already taken.'})
    if not clean_email:
        errors['email'] = 'Email is required.'
    else:
        try:
            validate_email(clean_email)
        except ValidationError:
            errors['email'] = 'Enter a valid email address.'
        else:
            if User.objects.filter(email__iexact=clean_email).exists():
                raise ConflitMetierError({'email': 'An account with this email already exists.'})
    if not password:
        errors['password'] = 'Password is required.'
    elif password != password_confirm:
        errors['password_confirm'] = 'Passwords do not match.'
    if errors:
        raise ValidationError(errors)
    temp_user = User(username=clean_username, email=clean_email)
    validate_password(password, user=temp_user)
    return User.objects.create_user(
        username=clean_username,
        email=clean_email,
        password=password,
        is_staff=False,
        is_superuser=False,
    )


def get_student_for_user(user):
    if not user or not user.is_authenticated or not user.email:
        return None
    return Etudiant.objects.select_related('universite').filter(email__iexact=user.email).first()


@transaction.atomic
def upsert_student_profile(
    user,
    nom,
    prenom,
    telephone,
    adresse,
    numero_etudiant,
    formation,
    niveau_etude,
    date_debut_formation,
    universite=None,
):
    if not user.email:
        raise ValidationError({'email': 'Your account needs an email address to create a student profile.'})
    existing = get_student_for_user(user)
    if existing is None:
        return creer_etudiant(
            nom=nom,
            prenom=prenom,
            email=user.email,
            telephone=telephone,
            adresse=adresse,
            numero_etudiant=numero_etudiant,
            formation=formation,
            niveau_etude=niveau_etude,
            date_debut_formation=date_debut_formation,
            universite=universite,
        )
    return modifier_instance(
        existing,
        {
            'universite': universite,
            'nom': nom,
            'prenom': prenom,
            'telephone': telephone,
            'adresse': adresse,
            'numero_etudiant': numero_etudiant,
            'formation': formation,
            'niveau_etude': niveau_etude,
            'date_debut_formation': date_debut_formation,
        },
        conflict_message='A student with this email or student number already exists.',
    )


def get_student_portal_summary(student):
    available_units = UniteLogement.objects.filter(statut='disponible').count()
    if student is None:
        return {
            'available_units': available_units,
            'applications_count': 0,
            'offers_count': 0,
            'contracts_count': 0,
            'unpaid_invoices_count': 0,
            'open_requests_count': 0,
            'open_complaints_count': 0,
        }
    contracts = Contrat.objects.filter(occupants=student)
    return {
        'available_units': available_units,
        'applications_count': Candidature.objects.filter(etudiant=student).count(),
        'offers_count': Offre.objects.filter(candidature__etudiant=student).count(),
        'contracts_count': contracts.count(),
        'unpaid_invoices_count': Facture.objects.filter(
            echeance__contrat__in=contracts,
            statut__in=('emise', 'partiellement_payee'),
        ).count(),
        'open_requests_count': DemandeMaintenance.objects.filter(
            etudiant=student,
            statut__in=('ouverte', 'en_cours'),
        ).count(),
        'open_complaints_count': Reclamation.objects.filter(
            etudiant=student,
            statut__in=('ouverte', 'en_cours'),
        ).count(),
    }


def get_database_counts():
    models_in_order = [
        ('1. Property', Residence),
        ('1. Property', Batiment),
        ('1. Property', Etage),
        ('1. Property', TypeLogement),
        ('1. Property', Equipement),
        ('1. Property', UniteLogement),
        ('1. Property', Tarif),
        ('1. Property', PeriodeIndisponibilite),
        ('1. Property', HistoriqueStatut),
        ('2. Students & Applications', Universite),
        ('2. Students & Applications', Etudiant),
        ('2. Students & Applications', ContactUrgence),
        ('2. Students & Applications', Garant),
        ('2. Students & Applications', Candidature),
        ('2. Students & Applications', Preference),
        ('2. Students & Applications', Document),
        ('3. Bookings & Finance', Offre),
        ('3. Bookings & Finance', Reservation),
        ('3. Bookings & Finance', Contrat),
        ('3. Bookings & Finance', Inspection),
        ('3. Bookings & Finance', ElementInventaire),
        ('3. Bookings & Finance', VerificationLocation),
        ('3. Bookings & Finance', Echeance),
        ('3. Bookings & Finance', Facture),
        ('3. Bookings & Finance', Paiement),
        ('3. Bookings & Finance', ReglementFacture),
        ('3. Bookings & Finance', Caution),
        ('3. Bookings & Finance', Deduction),
        ('3. Bookings & Finance', Remboursement),
        ('4. Maintenance & Users', CategorieIncident),
        ('4. Maintenance & Users', DemandeMaintenance),
        ('4. Maintenance & Users', Technicien),
        ('4. Maintenance & Users', Intervention),
        ('4. Maintenance & Users', Reclamation),
        ('4. Maintenance & Users', Role),
        ('4. Maintenance & Users', Utilisateur),
        ('4. Maintenance & Users', Personnel),
    ]
    rows = []
    total = 0
    for block, model in models_in_order:
        count = model.objects.count()
        total += count
        rows.append({
            'block': block,
            'model': model._meta.verbose_name_plural,
            'table': model._meta.db_table,
            'count': count,
        })
    return rows, total


@transaction.atomic
def reset_test_database():
    models_delete_order = [
        ReglementFacture,
        Deduction,
        Remboursement,
        Caution,
        Paiement,
        Facture,
        Echeance,
        ElementInventaire,
        Inspection,
        VerificationLocation,
        Contrat,
        Reservation,
        Offre,
        Document,
        Preference,
        Candidature,
        ContactUrgence,
        Garant,
        Intervention,
        DemandeMaintenance,
        Reclamation,
        Personnel,
        Utilisateur,
        Role,
        Technicien,
        CategorieIncident,
        Etudiant,
        Universite,
        HistoriqueStatut,
        PeriodeIndisponibilite,
        Tarif,
        UniteLogement,
        Equipement,
        TypeLogement,
        Etage,
        Batiment,
        Residence,
    ]
    deleted_total = 0
    for model in models_delete_order:
        count, _ = model.objects.all().delete()
        deleted_total += count
    return deleted_total


@transaction.atomic
def populate_test_database():
    from datetime import date

    if Residence.objects.exists():
        raise ConflitMetierError('Database already contains accommodation data. Reset it first before populating sample data.')

    res1 = creer_residence('Camden House', '10 Camden High Street', 'Camden', 'NW1 0JH', '02079460001', 'camden@housing.london', 'active')
    res2 = creer_residence('Shoreditch Loft', '42 Redchurch Street', 'Hackney', 'E2 7DP', '02079460002', 'shoreditch@housing.london', 'active')

    bat1 = creer_batiment(res1, 'North Block', '10 Camden High Street')
    bat2 = creer_batiment(res1, 'South Block', '14 Camden High Street')
    bat3 = creer_batiment(res2, 'East Wing', '42 Redchurch Street')

    et1 = creer_etage(bat1, 1)
    et2 = creer_etage(bat1, 2)
    et3 = creer_etage(bat2, 1)
    et4 = creer_etage(bat3, 1)

    t_studio = creer_type_logement('Studio', 2)
    t_single = creer_type_logement('Single Room', 1)
    t_shared = creer_type_logement('Shared Flat', 3)

    eq_wifi = creer_equipement('High-Speed Wi-Fi', 'Fiber broadband connection')
    eq_desk = creer_equipement('Study Desk', 'Ergonomic chair and desk')
    eq_laundry = creer_equipement('Washer-Dryer', 'In-unit laundry machine')

    u101 = creer_unite_logement(et1, t_studio, 'A101', 2, Decimal('28.50'), True, 'Double bed, desk, wardrobe', True, 'Bright corner studio', 'disponible', [eq_wifi, eq_desk])
    u102 = creer_unite_logement(et1, t_single, 'A102', 1, Decimal('18.00'), True, 'Single bed, desk', False, 'Quiet courtyard room', 'disponible', [eq_wifi, eq_desk])
    u201 = creer_unite_logement(et2, t_shared, 'A201', 3, Decimal('62.00'), False, 'Three beds, shared kitchen', True, 'Spacious flat for friends', 'disponible', [eq_wifi, eq_desk, eq_laundry])
    u301 = creer_unite_logement(et3, t_studio, 'B101', 2, Decimal('30.00'), True, 'Double bed, sofa', False, 'Modern studio', 'disponible', [eq_wifi, eq_laundry])
    u401 = creer_unite_logement(et4, t_single, 'E101', 1, Decimal('19.50'), True, 'Single bed, wardrobe', True, 'Newly renovated room', 'disponible', [eq_wifi, eq_desk])

    creer_tarif(res1, Decimal('1150.00'), date(2026, 9, 1), 'mensuel', date(2027, 8, 31), True)
    creer_tarif(res2, Decimal('1280.00'), date(2026, 9, 1), 'mensuel', date(2027, 8, 31), True)
    creer_periode_indisponibilite(u401, date(2027, 7, 15), date(2027, 8, 15), 'Summer refurbishment')
    changer_statut_unite(u301, 'maintenance')

    univ1 = creer_universite('UCL', 'Gower Street, London WC1E 6BT', 'https://www.ucl.ac.uk')
    univ2 = creer_universite('LSE', 'Houghton Street, London WC2A 2AE', 'https://www.lse.ac.uk')

    etu1 = creer_etudiant('Patel', 'Maya', 'maya.patel@ucl.ac.uk', '07700900101', '12 Bloomsbury Way', 'UCL1001', 'Computer Science', 'MSc', date(2026, 9, 20), univ1)
    etu2 = creer_etudiant('Bennett', 'Oliver', 'oliver.bennett@lse.ac.uk', '07700900102', '8 Strand, London', 'LSE2002', 'Economics', 'BSc', date(2026, 9, 20), univ2)
    etu3 = creer_etudiant('Martin', 'Clara', 'clara.martin@ucl.ac.uk', '07700900103', '5 Russell Square', 'UCL1003', 'Architecture', 'MA', date(2026, 9, 20), univ1)

    creer_contact_urgence(etu1, 'Patel', 'Raj', '07700900201', 'Father')
    creer_contact_urgence(etu2, 'Bennett', 'Emma', '07700900202', 'Mother')

    gar1 = creer_garant('Patel', 'Anita', 'Mother', '22 Kensington Rd', '07700900301', 'anita.patel@example.com', 'verifie')
    gar2 = creer_garant('Bennett', 'David', 'Father', '19 Chelsea Sq', '07700900302', 'david.bennett@example.com', 'en_attente')

    cand1 = creer_candidature(etu1, date(2026, 9, 1), 10, Decimal('1250.00'), date(2026, 6, 15), [gar1], 'acceptee', date(2026, 6, 20))
    cand2 = creer_candidature(etu2, date(2026, 9, 1), 9, Decimal('1300.00'), date(2026, 6, 18), [gar2], 'en_etude')
    cand3 = creer_candidature(etu3, date(2026, 9, 15), 12, Decimal('1100.00'), date(2026, 6, 22), [], 'soumise')

    ajouter_preference(cand1, 1, 'Camden', Decimal('1250.00'), t_studio)
    ajouter_preference(cand1, 2, 'Hackney', Decimal('1300.00'), t_single)
    ajouter_preference(cand2, 1, 'Camden', Decimal('1300.00'), t_shared)

    creer_document(cand1, 'Passport', 'documents/maya_passport.pdf', statut_verification='valide')
    creer_document(cand1, 'University Offer Letter', 'documents/maya_ucl.pdf', statut_verification='valide')
    creer_document(cand2, 'Passport', 'documents/oliver_passport.pdf', statut_verification='en_attente')

    offre1 = creer_offre(cand1, u101, date(2026, 8, 1), Decimal('1150.00'), date(2026, 6, 21))
    creer_offre(cand1, u102, date(2026, 8, 1), Decimal('980.00'), date(2026, 6, 21))
    creer_offre(cand2, u201, date(2026, 8, 10), Decimal('950.00'), date(2026, 6, 25))

    res_conf = accepter_offre_et_reserver(offre1, date(2026, 9, 1), date(2027, 6, 30), date(2026, 6, 25))
    creer_reservation(u102, date(2026, 9, 1), date(2027, 5, 31), date_reservation=date(2026, 6, 28), statut='en_attente')

    contrat1 = creer_contrat_depuis_reservation(res_conf, Decimal('1150.00'), 'mensuel', date(2026, 6, 26))
    ajouter_occupant_contrat(contrat1, etu2)

    creer_inspection(contrat1, 'entree', date(2026, 9, 1), 'Clean unit, all keys handed over', [
        {'nom': 'Front Door Lock', 'etat': 'Good', 'commentaire': '2 keys provided'},
        {'nom': 'Desk & Chair', 'etat': 'New', 'commentaire': ''},
    ])
    creer_inspection(contrat1, 'intermediaire', date(2027, 1, 15), 'Routine winter check')

    creer_verification_location(etu1, 'UK Share Code', 'Valid', date(2026, 6, 24))
    creer_verification_location(etu2, 'Passport', 'Pending', date(2026, 6, 26))

    echeances = generer_echeances(contrat1, 3, date(2026, 9, 1))
    fact1 = facturer_echeance(echeances[0], date(2026, 8, 20))
    fact2 = facturer_echeance(echeances[1], date(2026, 9, 20))

    pay1 = creer_paiement(Decimal('1500.00'), 'Bank transfer', 'PAY-DEMO-001', date(2026, 8, 25), 'recu')
    affecter_paiement_facture(pay1, fact1, Decimal('1150.00'))
    affecter_paiement_facture(pay1, fact2, Decimal('350.00'))

    caution1 = enregistrer_caution(contrat1, Decimal('1200.00'), date(2026, 8, 22))
    ajouter_deduction(caution1, Decimal('150.00'), 'Replacement key fob', date(2027, 6, 30))
    enregistrer_remboursement(caution1, Decimal('1050.00'), 'REF-DEMO-001', date(2027, 7, 5))

    cat_plumb = creer_categorie_incident('Plumbing', 'Leaks, taps, drainage')
    cat_elec = creer_categorie_incident('Electrical', 'Lighting, sockets, breakers')

    dem1 = creer_demande_maintenance(etu1, cat_plumb, 'Kitchen sink tap dripping', u101, 'normale')
    creer_demande_maintenance(etu2, cat_elec, 'Bedroom ceiling light flickers', u201, 'haute')

    tech1 = creer_technicien('Smith', 'Ben', '07700900401', 'ben.smith@housing.london')
    creer_intervention(dem1, tech1, diagnostic='Worn washer', travail_effectue='Replaced tap washer', duree=35, observations='Tested with no leaks', resoudre=True)

    creer_reclamation(etu3, 'Heating schedule', 'Hallway radiators turn off early in the evening.', statut='ouverte')

    r_admin = creer_role('Manager', 'Full residence operations access')
    r_staff = creer_role('Reception', 'Front desk and student support')
    usr_mgr = creer_utilisateur(r_admin, 'manager@housing.london', 'ManagerPass!2026', statut='actif')
    creer_utilisateur(r_staff, 'reception@housing.london', 'ReceptionPass!2026', statut='actif')
    creer_personnel('Taylor', 'Sophie', '07700900501', 'sophie.taylor@housing.london', 'Residence Manager', utilisateur=usr_mgr)
    creer_personnel('Smith', 'Ben', '07700900401', 'ben.smith@housing.london', 'Maintenance Technician', technicien=tech1)

    _, total = get_database_counts()
    return total
