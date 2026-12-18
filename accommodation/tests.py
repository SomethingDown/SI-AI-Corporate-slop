import json
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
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
from .services import (
    ConflitMetierError,
    accepter_offre_et_reserver,
    affecter_paiement_facture,
    ajouter_deduction,
    ajouter_occupant_contrat,
    ajouter_preference,
    calculer_solde_caution,
    changer_statut_unite,
    creer_batiment,
    creer_candidature,
    creer_categorie_incident,
    creer_contrat_depuis_reservation,
    creer_demande_maintenance,
    creer_document,
    creer_etage,
    creer_inspection,
    creer_intervention,
    creer_offre,
    creer_paiement,
    creer_residence,
    creer_role,
    creer_technicien,
    creer_utilisateur,
    enregistrer_caution,
    enregistrer_remboursement,
    facturer_echeance,
    generer_echeances,
    get_database_counts,
)


class AccommodationBaseTestCase(TestCase):
    def setUp(self):
        self.residence = creer_residence(
            nom='Camden House',
            adresse='10 Camden High Street',
            borough='Camden',
            postcode='NW1 0JH',
            telephone='02079460001',
            email='camden@housing.london',
        )
        self.batiment = creer_batiment(self.residence, 'Bloc A', '10 Camden High Street')
        self.etage = creer_etage(self.batiment, 2)
        self.type_studio = TypeLogement.objects.create(libelle='Studio', capacite_max=2)
        self.equipement = Equipement.objects.create(nom='Wifi', description='Fibre optique')
        self.unite = UniteLogement.objects.create(
            etage=self.etage,
            type_logement=self.type_studio,
            numero='A201',
            capacite=2,
            superficie=Decimal('24.50'),
            salle_bain_privee=True,
            mobilier='Lit, bureau, armoire',
            accessibilite=True,
            statut='disponible',
        )
        self.unite.equipements.add(self.equipement)
        self.universite = Universite.objects.create(
            nom='University College London',
            adresse='Gower Street, London',
            site_web='https://www.ucl.ac.uk',
        )
        self.etudiant1 = Etudiant.objects.create(
            universite=self.universite,
            nom='Dupont',
            prenom='Claire',
            email='claire.dupont@ucl.ac.uk',
            telephone='07700900001',
            adresse='15 Bloomsbury Way',
            numero_etudiant='ETU001',
            formation='Informatique',
            niveau_etude='M1',
            date_debut_formation=date(2026, 9, 15),
        )
        self.etudiant2 = Etudiant.objects.create(
            universite=self.universite,
            nom='Martin',
            prenom='Lucas',
            email='lucas.martin@ucl.ac.uk',
            telephone='07700900002',
            adresse='22 Russell Square',
            numero_etudiant='ETU002',
            formation='Mathématiques',
            niveau_etude='M1',
            date_debut_formation=date(2026, 9, 15),
        )
        self.etudiant3 = Etudiant.objects.create(
            universite=self.universite,
            nom='Bernard',
            prenom='Emma',
            email='emma.bernard@ucl.ac.uk',
            telephone='07700900003',
            adresse='8 Bedford Place',
            numero_etudiant='ETU003',
            formation='Physique',
            niveau_etude='M2',
            date_debut_formation=date(2026, 9, 15),
        )
        self.garant = Garant.objects.create(
            nom='Dupont',
            prenom='Marc',
            relation='Père',
            adresse='12 Rue de Paris, Lyon',
            telephone='0600000001',
            email='marc.dupont@example.com',
        )
        self.candidature = creer_candidature(
            etudiant=self.etudiant1,
            date_soumission=date(2026, 7, 1),
            date_arrivee=date(2026, 9, 1),
            duree_souhaitee=10,
            budget=Decimal('1200.00'),
            garants=[self.garant],
        )


class ModelesEtContraintesTests(AccommodationBaseTestCase):
    def test_toutes_les_entites_peuvent_etre_creees(self):
        Tarif.objects.create(
            residence=self.residence,
            montant=Decimal('1150.00'),
            periodicite='mensuel',
            date_debut=date(2026, 9, 1),
            charges_incluses=True,
        )
        PeriodeIndisponibilite.objects.create(
            unite_logement=self.unite,
            date_debut=date(2027, 8, 1),
            date_fin=date(2027, 8, 15),
            motif='Travaux de rénovation',
        )
        changer_statut_unite(self.unite, 'maintenance')
        ContactUrgence.objects.create(
            etudiant=self.etudiant1,
            nom='Dupont',
            prenom='Anne',
            telephone='0600000002',
            relation='Mère',
        )
        ajouter_preference(self.candidature, 1, 'Camden', Decimal('1200.00'), self.type_studio)
        Document.objects.create(
            candidature=self.candidature,
            type_document='Passeport',
            chemin_fichier='documents/passeport.pdf',
            date_upload=timezone.now(),
        )
        VerificationLocation.objects.create(
            etudiant=self.etudiant1,
            date_verification=date(2026, 8, 1),
            methode='Share code',
            resultat='Valide',
        )
        Reclamation.objects.create(
            etudiant=self.etudiant1,
            date_creation=timezone.now(),
            objet='Bruit nocturne',
            description='Nuisances dans le couloir',
        )
        role = creer_role('Gestionnaire', 'Gestion opérationnelle')
        utilisateur = creer_utilisateur(role, 'admin.camden@housing.london', 'MotDePasse!2026')
        technicien = Technicien.objects.create(
            nom='Leroy',
            prenom='Paul',
            telephone='07700900099',
            email='paul.leroy@housing.london',
        )
        Personnel.objects.create(
            utilisateur=utilisateur,
            technicien=technicien,
            nom='Leroy',
            prenom='Paul',
            telephone='07700900099',
            email='paul.leroy@housing.london',
            fonction='Technicien référent',
        )
        categorie = CategorieIncident.objects.create(libelle='Plomberie', description='Fuites et sanitaires')
        demande = creer_demande_maintenance(self.etudiant1, categorie, 'Fuite sous le lavabo', self.unite)
        creer_intervention(demande, technicien=technicien, diagnostic='Joint usé', duree=30, resoudre=True)

        self.assertEqual(Residence.objects.count(), 1)
        self.assertEqual(Batiment.objects.count(), 1)
        self.assertEqual(Etage.objects.count(), 1)
        self.assertEqual(UniteLogement.objects.count(), 1)
        self.assertEqual(HistoriqueStatut.objects.count(), 1)
        self.assertEqual(Preference.objects.count(), 1)
        self.assertEqual(Document.objects.count(), 1)
        self.assertEqual(VerificationLocation.objects.count(), 1)
        self.assertEqual(Reclamation.objects.count(), 1)
        self.assertEqual(Personnel.objects.count(), 1)
        self.assertEqual(Intervention.objects.count(), 1)

    def test_utilisateur_mot_de_passe_hache(self):
        role = creer_role('Support', 'Support résidents')
        utilisateur = creer_utilisateur(role, 'support@housing.london', 'SecretPass#42')
        self.assertNotEqual(utilisateur.mot_de_passe, 'SecretPass#42')
        self.assertTrue(utilisateur.mot_de_passe.startswith('pbkdf2_'))
        self.assertTrue(utilisateur.check_password('SecretPass#42'))
        self.assertFalse(utilisateur.check_password('autre'))
        utilisateur.set_password('NouveauPass#99')
        utilisateur.save(update_fields=['mot_de_passe'])
        utilisateur.refresh_from_db()
        self.assertTrue(utilisateur.check_password('NouveauPass#99'))
        self.assertFalse(utilisateur.check_password('SecretPass#42'))
        with self.assertRaises(ValidationError):
            creer_utilisateur(role, 'vide@housing.london', '   ')

    def test_unicite_etudiant_et_preference_rang(self):
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                Etudiant.objects.create(
                    nom='Test',
                    prenom='Doublon',
                    email='claire.dupont@ucl.ac.uk',
                    telephone='07700900010',
                    adresse='1 Road',
                    numero_etudiant='ETU999',
                    formation='Droit',
                    niveau_etude='L3',
                    date_debut_formation=date(2026, 9, 15),
                )
        ajouter_preference(self.candidature, 1, 'Camden', Decimal('1200.00'), self.type_studio)
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                Preference.objects.create(
                    candidature=self.candidature,
                    rang=1,
                    borough_souhaite='Islington',
                    budget_max=Decimal('1100.00'),
                )

    def test_check_constraint_reglement_montant_positif(self):
        reservation = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 30),
            statut='confirmee',
        )
        contrat = creer_contrat_depuis_reservation(reservation, Decimal('1000.00'))
        echeance = generer_echeances(contrat, 1, date(2026, 9, 1))[0]
        facture = facturer_echeance(echeance)
        paiement = Paiement.objects.create(
            date_paiement=date(2026, 9, 1),
            montant=Decimal('1000.00'),
            methode='virement',
            reference='PAY-CHK-001',
        )
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                ReglementFacture.objects.create(
                    paiement=paiement,
                    facture=facture,
                    montant_affecte=Decimal('0.00'),
                )

    def test_document_statut_verification(self):
        doc = creer_document(self.candidature, 'Passeport', 'docs/p.pdf', statut_verification='en_attente')
        self.assertEqual(doc.statut_verification, 'en_attente')
        doc.statut_verification = 'valide'
        doc.full_clean()
        doc.save()
        doc.refresh_from_db()
        self.assertEqual(doc.statut_verification, 'valide')
        doc.statut_verification = 'invalide'
        with self.assertRaises(ValidationError):
            doc.full_clean()


class ReglesMetierTests(AccommodationBaseTestCase):
    def test_regle_01_residence_contient_plusieurs_batiments(self):
        batiment2 = creer_batiment(self.residence, 'Bloc B', '12 Camden High Street')
        self.assertEqual(self.residence.batiments.count(), 2)
        self.assertEqual(self.batiment.residence, self.residence)
        self.assertEqual(batiment2.residence, self.residence)

    def test_regle_02_batiment_contient_plusieurs_etages(self):
        etage3 = creer_etage(self.batiment, 3)
        self.assertEqual(self.batiment.etages.count(), 2)
        self.assertEqual(self.etage.batiment, self.batiment)
        self.assertEqual(etage3.batiment, self.batiment)
        with self.assertRaises(ProtectedError):
            self.etage.delete()

    def test_regle_03_etudiant_depose_plusieurs_candidatures(self):
        candidature2 = creer_candidature(
            etudiant=self.etudiant1,
            date_soumission=date(2026, 7, 5),
            date_arrivee=date(2026, 10, 1),
            duree_souhaitee=6,
            budget=Decimal('1300.00'),
        )
        self.assertEqual(self.etudiant1.candidatures.count(), 2)
        self.assertEqual(self.candidature.etudiant, self.etudiant1)
        self.assertEqual(candidature2.etudiant, self.etudiant1)

    def test_regle_04_candidature_preferences_ordonnees_par_rang(self):
        ajouter_preference(self.candidature, 2, 'Hackney', Decimal('1150.00'), self.type_studio)
        ajouter_preference(self.candidature, 1, 'Camden', Decimal('1200.00'), self.type_studio)
        rangs = list(self.candidature.preferences.order_by('rang').values_list('rang', flat=True))
        self.assertEqual(rangs, [1, 2])
        with self.assertRaises(ValidationError):
            ajouter_preference(self.candidature, 1, 'Islington', Decimal('1100.00'), self.type_studio)
        with self.assertRaises(ValidationError):
            ajouter_preference(self.candidature, 0, 'Brent', Decimal('1000.00'), self.type_studio)

    def test_regle_05_candidature_plusieurs_offres(self):
        offre1 = creer_offre(
            self.candidature,
            self.unite,
            date_expiration=date(2026, 7, 20),
            montant_estime=Decimal('1100.00'),
            date_offre=date(2026, 7, 5),
        )
        offre2 = creer_offre(
            self.candidature,
            self.unite,
            date_expiration=date(2026, 7, 30),
            montant_estime=Decimal('1150.00'),
            date_offre=date(2026, 7, 10),
        )
        self.assertEqual(self.candidature.offres.count(), 2)
        self.assertEqual(offre1.candidature, self.candidature)
        self.assertEqual(offre2.candidature, self.candidature)
        with self.assertRaises(ValidationError):
            creer_offre(
                self.candidature,
                self.unite,
                date_expiration=date(2026, 7, 1),
                montant_estime=Decimal('1100.00'),
                date_offre=date(2026, 7, 10),
            )

    def test_regle_06_reservation_unite_et_periode(self):
        res = Reservation(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='en_attente',
        )
        res.full_clean()
        res.save()
        self.assertEqual(res.unite_logement, self.unite)
        self.assertEqual(res.date_arrivee, date(2026, 9, 1))
        self.assertEqual(res.date_depart, date(2027, 6, 1))
        res_invalide = Reservation(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2026, 9, 1),
            statut='en_attente',
        )
        with self.assertRaises(ValidationError):
            res_invalide.full_clean()

    def test_regle_07_non_chevauchement_reservations_confirmees(self):
        offre1 = creer_offre(
            self.candidature,
            self.unite,
            date_expiration=date(2026, 7, 20),
            montant_estime=Decimal('1100.00'),
            date_offre=date(2026, 7, 5),
        )
        res1 = accepter_offre_et_reserver(
            offre1,
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 1, 1),
            date_reservation=date(2026, 7, 10),
        )
        self.assertEqual(res1.statut, 'confirmee')
        offre1.refresh_from_db()
        self.assertEqual(offre1.statut, 'acceptee')

        offre2 = creer_offre(
            self.candidature,
            self.unite,
            date_expiration=date(2026, 7, 25),
            montant_estime=Decimal('1100.00'),
            date_offre=date(2026, 7, 12),
        )
        with self.assertRaises(ConflitMetierError):
            accepter_offre_et_reserver(
                offre2,
                date_arrivee=date(2026, 12, 1),
                date_depart=date(2027, 3, 1),
                date_reservation=date(2026, 7, 15),
            )

        res_consecutive = accepter_offre_et_reserver(
            offre2,
            date_arrivee=date(2027, 1, 1),
            date_depart=date(2027, 6, 1),
            date_reservation=date(2026, 7, 15),
        )
        self.assertEqual(res_consecutive.statut, 'confirmee')

        PeriodeIndisponibilite.objects.create(
            unite_logement=self.unite,
            date_debut=date(2027, 7, 10),
            date_fin=date(2027, 7, 12),
            motif='Maintenance électrique',
        )
        offre3 = creer_offre(
            self.candidature,
            self.unite,
            date_expiration=date(2026, 7, 30),
            montant_estime=Decimal('1100.00'),
            date_offre=date(2026, 7, 16),
        )
        with self.assertRaises(ConflitMetierError):
            accepter_offre_et_reserver(
                offre3,
                date_arrivee=date(2027, 7, 1),
                date_depart=date(2027, 8, 1),
                date_reservation=date(2026, 7, 18),
            )

    def test_regle_08_contrat_depuis_reservation_acceptee(self):
        res_attente = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='en_attente',
        )
        with self.assertRaises(ValidationError):
            creer_contrat_depuis_reservation(res_attente, Decimal('1000.00'))

        res_conf = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 11),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='confirmee',
        )
        creer_contrat_depuis_reservation(res_conf, Decimal('1000.00'))
        with self.assertRaises(ConflitMetierError):
            creer_contrat_depuis_reservation(res_conf, Decimal('1000.00'))

    def test_regle_09_contrat_genere_plusieurs_echeances(self):
        reservation = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='confirmee',
        )
        contrat = creer_contrat_depuis_reservation(reservation, Decimal('1000.00'))
        echeances = generer_echeances(contrat, 3, date(2026, 9, 1))
        self.assertEqual(len(echeances), 3)
        self.assertEqual(contrat.echeances.count(), 3)
        facturer_echeance(echeances[0])
        self.assertEqual(echeances[0].statut, 'facturee')
        with self.assertRaises(ConflitMetierError):
            facturer_echeance(echeances[0])
        with self.assertRaises(ProtectedError):
            echeances[0].delete()

    def test_regle_10_paiement_reparti_et_paiements_partiels(self):
        reservation = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='confirmee',
        )
        contrat = creer_contrat_depuis_reservation(reservation, Decimal('1000.00'))
        echeances = generer_echeances(contrat, 2, date(2026, 9, 1))
        facture1 = facturer_echeance(echeances[0])
        facture2 = facturer_echeance(echeances[1])
        paiement1 = Paiement.objects.create(
            date_paiement=date(2026, 9, 2),
            montant=Decimal('1200.00'),
            methode='virement',
            reference='PAY-001',
        )
        affecter_paiement_facture(paiement1, facture1, Decimal('1000.00'))
        facture1.refresh_from_db()
        echeances[0].refresh_from_db()
        self.assertEqual(facture1.statut, 'payee')
        self.assertEqual(echeances[0].statut, 'payee')

        with self.assertRaises(ValidationError):
            affecter_paiement_facture(paiement1, facture2, Decimal('300.00'))

        affecter_paiement_facture(paiement1, facture2, Decimal('200.00'))
        facture2.refresh_from_db()
        self.assertEqual(facture2.statut, 'partiellement_payee')
        self.assertEqual(paiement1.factures.count(), 2)

        paiement2 = Paiement.objects.create(
            date_paiement=date(2026, 9, 5),
            montant=Decimal('1000.00'),
            methode='carte',
            reference='PAY-002',
        )
        with self.assertRaises(ValidationError):
            affecter_paiement_facture(paiement2, facture2, Decimal('900.00'))
        affecter_paiement_facture(paiement2, facture2, Decimal('800.00'))
        facture2.refresh_from_db()
        self.assertEqual(facture2.statut, 'payee')
        self.assertEqual(facture2.paiements.count(), 2)

    def test_regle_11_caution_distinguee_des_loyers(self):
        reservation = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='confirmee',
        )
        contrat = creer_contrat_depuis_reservation(reservation, Decimal('1000.00'))
        echeance = generer_echeances(contrat, 1, date(2026, 9, 1))[0]
        facture = facturer_echeance(echeance)
        paiement_loyer = Paiement.objects.create(
            date_paiement=date(2026, 9, 1),
            montant=Decimal('1000.00'),
            methode='virement',
            reference='PAY-LOYER-01',
        )
        affecter_paiement_facture(paiement_loyer, facture, Decimal('1000.00'))

        caution = enregistrer_caution(contrat, Decimal('1500.00'), date(2026, 8, 25))
        self.assertEqual(Paiement.objects.count(), 1)
        self.assertEqual(Caution.objects.count(), 1)
        self.assertFalse(any(f.related_model is Paiement for f in Caution._meta.get_fields() if f.is_relation))
        with self.assertRaises(ConflitMetierError):
            enregistrer_caution(contrat, Decimal('1500.00'), date(2026, 8, 26))
        ajouter_deduction(caution, Decimal('300.00'), 'Nettoyage fin de bail', date(2027, 6, 2))
        self.assertEqual(calculer_solde_caution(caution), Decimal('1200.00'))
        with self.assertRaises(ValidationError):
            enregistrer_remboursement(caution, Decimal('1300.00'), 'RMB-ERR', date(2027, 6, 5))
        enregistrer_remboursement(caution, Decimal('1200.00'), 'RMB-001', date(2027, 6, 5))
        caution.refresh_from_db()
        self.assertEqual(caution.statut, 'soldee')
        self.assertEqual(calculer_solde_caution(caution), Decimal('0.00'))

    def test_regle_12_demande_maintenance_plusieurs_interventions(self):
        categorie = CategorieIncident.objects.create(libelle='Électricité')
        demande = creer_demande_maintenance(self.etudiant1, categorie, 'Prise cassée', self.unite)
        creer_intervention(demande, diagnostic='Diagnostic initial')
        demande.refresh_from_db()
        self.assertEqual(demande.statut, 'en_cours')
        self.assertIsNone(demande.date_resolution)

        creer_intervention(demande, travail_effectue='Prise remplacée', duree=45, resoudre=True)
        demande.refresh_from_db()
        self.assertEqual(demande.interventions.count(), 2)
        self.assertEqual(demande.statut, 'resolue')
        self.assertIsNotNone(demande.date_resolution)

    def test_regle_13_inspections_entree_et_sortie(self):
        reservation = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='confirmee',
        )
        contrat = creer_contrat_depuis_reservation(reservation, Decimal('1000.00'))
        inspection_entree = creer_inspection(
            contrat,
            'entree',
            date_inspection=date(2026, 9, 1),
            observations='Bon état général',
            elements=[
                {'nom': 'Fenêtre', 'etat': 'Bon'},
                {'nom': 'Sol', 'etat': 'Neuf', 'commentaire': 'Aucune trace'},
            ],
        )
        inspection_sortie = creer_inspection(
            contrat,
            'sortie',
            date_inspection=date(2027, 6, 1),
            observations='Conforme',
        )
        self.assertEqual(inspection_entree.elements.count(), 2)
        self.assertEqual(inspection_sortie.type_inspection, 'sortie')
        self.assertEqual(contrat.inspections.count(), 2)
        with self.assertRaises(ValidationError):
            creer_inspection(contrat, 'invalide', date_inspection=date(2027, 6, 2))

    def test_regle_14_capacite_maximale_occupants(self):
        with self.assertRaises(ValidationError):
            invalide = UniteLogement(
                etage=self.etage,
                type_logement=self.type_studio,
                numero='A999',
                capacite=5,
                superficie=Decimal('25.00'),
            )
            invalide.full_clean()
        offre = creer_offre(
            self.candidature,
            self.unite,
            date_expiration=date(2026, 7, 20),
            montant_estime=Decimal('1000.00'),
            date_offre=date(2026, 7, 5),
        )
        res_ok = accepter_offre_et_reserver(
            offre,
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            date_reservation=date(2026, 7, 10),
        )
        contrat = creer_contrat_depuis_reservation(res_ok, Decimal('1000.00'))
        self.assertEqual(contrat.occupants.count(), 1)
        ajouter_occupant_contrat(contrat, self.etudiant2)
        self.assertEqual(contrat.occupants.count(), 2)
        with self.assertRaises(ValidationError):
            ajouter_occupant_contrat(contrat, self.etudiant3)


class VuesHttpTests(AccommodationBaseTestCase):
    def setUp(self):
        super().setUp()
        self.admin_user = User.objects.create_superuser(
            username='api_admin',
            email='api_admin@housing.london',
            password='AdminTestPassword!2026',
        )
        self.client.force_login(self.admin_user)

    def _post_json(self, url, payload):
        return self.client.post(url, data=json.dumps(payload), content_type='application/json')

    def _patch_json(self, url, payload):
        return self.client.patch(url, data=json.dumps(payload), content_type='application/json')

    def test_accueil_et_residences(self):
        resp = self.client.get(reverse('accommodation:accueil'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['residences'], 1)

        resp_list = self.client.get(reverse('accommodation:residences'))
        self.assertEqual(resp_list.status_code, 200)
        self.assertEqual(len(resp_list.json()['residences']), 1)

        resp_create = self._post_json(
            reverse('accommodation:residences'),
            {
                'nom': 'Shoreditch Loft',
                'adresse': '5 Redchurch Street',
                'borough': 'Hackney',
                'postcode': 'E2 7DJ',
                'telephone': '02079460002',
                'email': 'shoreditch@housing.london',
            },
        )
        self.assertEqual(resp_create.status_code, 201)
        self.assertEqual(Residence.objects.count(), 2)

    def test_erreurs_http_400_404_405_409(self):
        r_405 = self.client.delete(reverse('accommodation:residences'))
        self.assertEqual(r_405.status_code, 405)
        self.assertIn('erreurs', r_405.json())
        self.assertIn('Allow', r_405.headers)

        r_404 = self.client.get(reverse('accommodation:residence_detail', args=[99999]))
        self.assertEqual(r_404.status_code, 404)
        self.assertIn('erreurs', r_404.json())

        r_400_json = self.client.post(
            reverse('accommodation:residences'),
            data='{invalide',
            content_type='application/json',
        )
        self.assertEqual(r_400_json.status_code, 400)

        r_400_fk = self._post_json(
            reverse('accommodation:batiments'),
            {'id_residence': 'abc', 'nom': 'Bloc X', 'adresse': '1 Road'},
        )
        self.assertEqual(r_400_fk.status_code, 400)

        r_404_fk = self._post_json(
            reverse('accommodation:batiments'),
            {'id_residence': 99999, 'nom': 'Bloc X', 'adresse': '1 Road'},
        )
        self.assertEqual(r_404_fk.status_code, 404)

        r_dup_type = self._post_json(
            reverse('accommodation:types_logement'),
            {'libelle': 'Studio', 'capacite_max': 2},
        )
        self.assertEqual(r_dup_type.status_code, 409)

    def test_endpoints_bloc_1_immobilier(self):
        r_res = self.client.get(reverse('accommodation:residence_detail', args=[self.residence.id_residence]))
        self.assertEqual(r_res.status_code, 200)

        r_bat = self._post_json(
            reverse('accommodation:batiments'),
            {'id_residence': self.residence.id_residence, 'nom': 'Bloc B', 'adresse': '12 Camden High Street'},
        )
        self.assertEqual(r_bat.status_code, 201)
        id_bat = r_bat.json()['id_batiment']
        self.assertEqual(self.client.get(reverse('accommodation:batiments')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:batiment_detail', args=[id_bat])).status_code, 200)

        r_et = self._post_json(reverse('accommodation:etages'), {'id_batiment': id_bat, 'numero': 3})
        self.assertEqual(r_et.status_code, 201)
        id_et = r_et.json()['id_etage']
        self.assertEqual(self.client.get(reverse('accommodation:etages')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:etage_detail', args=[id_et])).status_code, 200)

        r_type = self._post_json(reverse('accommodation:types_logement'), {'libelle': 'Duplex', 'capacite_max': 4})
        self.assertEqual(r_type.status_code, 201)
        id_type = r_type.json()['id_type']
        self.assertEqual(self.client.get(reverse('accommodation:types_logement')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:type_logement_detail', args=[id_type])).status_code, 200)

        r_eq = self._post_json(reverse('accommodation:equipements'), {'nom': 'Balcon', 'description': 'Vue rue'})
        self.assertEqual(r_eq.status_code, 201)
        id_eq = r_eq.json()['id_equipement']
        self.assertEqual(self.client.get(reverse('accommodation:equipements')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:equipement_detail', args=[id_eq])).status_code, 200)

        r_un = self._post_json(
            reverse('accommodation:unites'),
            {
                'id_etage': id_et,
                'id_type': id_type,
                'numero': 'B301',
                'capacite': 3,
                'superficie': '48.00',
                'equipements': [id_eq],
            },
        )
        self.assertEqual(r_un.status_code, 201)
        id_un = r_un.json()['id_unite']
        self.assertEqual(self.client.get(reverse('accommodation:unites')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:unite_detail', args=[id_un])).status_code, 200)

        r_tar = self._post_json(
            reverse('accommodation:tarifs'),
            {
                'id_residence': self.residence.id_residence,
                'montant': '1400.00',
                'periodicite': 'mensuel',
                'date_debut': '2026-09-01',
                'charges_incluses': True,
            },
        )
        self.assertEqual(r_tar.status_code, 201)
        id_tar = r_tar.json()['id_tarif']
        self.assertEqual(self.client.get(reverse('accommodation:tarifs')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:tarif_detail', args=[id_tar])).status_code, 200)

        r_per = self._post_json(
            reverse('accommodation:periodes_indisponibilite'),
            {'id_unite': id_un, 'date_debut': '2027-08-01', 'date_fin': '2027-08-15', 'motif': 'Travaux'},
        )
        self.assertEqual(r_per.status_code, 201)
        id_per = r_per.json()['id_periode']
        self.assertEqual(self.client.get(reverse('accommodation:periodes_indisponibilite')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:periode_indisponibilite_detail', args=[id_per])).status_code, 200)

        r_hist = self._post_json(reverse('accommodation:unite_statut', args=[id_un]), {'statut': 'maintenance'})
        self.assertEqual(r_hist.status_code, 200)
        id_hist = r_hist.json()['id_historique']
        self.assertEqual(self.client.get(reverse('accommodation:historiques_statut')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:historique_statut_detail', args=[id_hist])).status_code, 200)

    def test_endpoints_bloc_2_etudiants(self):
        r_univ = self._post_json(
            reverse('accommodation:universites'),
            {'nom': 'LSE', 'adresse': 'Houghton Street, London', 'site_web': 'https://www.lse.ac.uk'},
        )
        self.assertEqual(r_univ.status_code, 201)
        id_univ = r_univ.json()['id_universite']
        self.assertEqual(self.client.get(reverse('accommodation:universites')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:universite_detail', args=[id_univ])).status_code, 200)

        r_etu = self._post_json(
            reverse('accommodation:etudiants'),
            {
                'id_universite': id_univ,
                'nom': 'Lee',
                'prenom': 'Hannah',
                'email': 'hannah.lee@lse.ac.uk',
                'telephone': '07700900555',
                'adresse': '3 Holborn, London',
                'numero_etudiant': 'ETU555',
                'formation': 'Finance',
                'niveau_etude': 'M1',
                'date_debut_formation': '2026-09-20',
            },
        )
        self.assertEqual(r_etu.status_code, 201)
        id_etu = r_etu.json()['id_etudiant']
        self.assertEqual(self.client.get(reverse('accommodation:etudiants')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:etudiant_detail', args=[id_etu])).status_code, 200)

        r_cu = self._post_json(
            reverse('accommodation:contacts_urgence'),
            {'id_etudiant': id_etu, 'nom': 'Lee', 'prenom': 'David', 'telephone': '07700900556', 'relation': 'Père'},
        )
        self.assertEqual(r_cu.status_code, 201)
        id_cu = r_cu.json()['id_contact']
        self.assertEqual(self.client.get(reverse('accommodation:contacts_urgence')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:contact_urgence_detail', args=[id_cu])).status_code, 200)

        r_gar = self._post_json(
            reverse('accommodation:garants'),
            {
                'nom': 'Lee',
                'prenom': 'Grace',
                'relation': 'Mère',
                'adresse': '14 Richmond',
                'telephone': '07700900557',
                'email': 'grace.lee@example.com',
            },
        )
        self.assertEqual(r_gar.status_code, 201)
        id_gar = r_gar.json()['id_garant']
        self.assertEqual(self.client.get(reverse('accommodation:garants')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:garant_detail', args=[id_gar])).status_code, 200)

        r_cand = self._post_json(
            reverse('accommodation:candidatures'),
            {
                'id_etudiant': id_etu,
                'date_arrivee': '2026-09-01',
                'duree_souhaitee': 10,
                'budget': '1300.00',
                'garants': [id_gar],
            },
        )
        self.assertEqual(r_cand.status_code, 201)
        id_cand = r_cand.json()['id_candidature']
        self.assertEqual(self.client.get(reverse('accommodation:candidatures')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:candidature_detail', args=[id_cand])).status_code, 200)

        r_pref = self._post_json(
            reverse('accommodation:preferences'),
            {
                'id_candidature': id_cand,
                'id_type': self.type_studio.id_type,
                'rang': 1,
                'borough_souhaite': 'Camden',
                'budget_max': '1300.00',
            },
        )
        self.assertEqual(r_pref.status_code, 201)
        id_pref = r_pref.json()['id_preference']
        self.assertEqual(self.client.get(reverse('accommodation:preferences')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:preference_detail', args=[id_pref])).status_code, 200)

        r_doc = self._post_json(
            reverse('accommodation:documents'),
            {'id_candidature': id_cand, 'type_document': 'Visa', 'chemin_fichier': 'docs/visa.pdf'},
        )
        self.assertEqual(r_doc.status_code, 201)
        id_doc = r_doc.json()['id_document']
        self.assertEqual(self.client.get(reverse('accommodation:documents')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:document_detail', args=[id_doc])).status_code, 200)

    def test_endpoints_bloc_3_et_4_complets(self):
        r_offre = self._post_json(
            reverse('accommodation:offres'),
            {
                'id_candidature': self.candidature.id_candidature,
                'id_unite': self.unite.id_unite,
                'date_offre': '2026-07-05',
                'date_expiration': '2026-07-25',
                'montant_estime': '1050.00',
            },
        )
        self.assertEqual(r_offre.status_code, 201)
        id_offre = r_offre.json()['id_offre']
        self.assertEqual(self.client.get(reverse('accommodation:offres')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:offre_detail', args=[id_offre])).status_code, 200)

        r_acc = self._post_json(
            reverse('accommodation:accepter_offre', args=[id_offre]),
            {'date_reservation': '2026-07-10', 'date_arrivee': '2026-09-01', 'date_depart': '2027-06-01'},
        )
        self.assertEqual(r_acc.status_code, 201)
        id_reservation = r_acc.json()['id_reservation']
        self.assertEqual(self.client.get(reverse('accommodation:reservations')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:reservation_detail', args=[id_reservation])).status_code, 200)

        r_contrat = self._post_json(
            reverse('accommodation:creer_contrat', args=[id_reservation]),
            {'loyer': '1050.00', 'periodicite': 'mensuel', 'date_creation': '2026-07-11'},
        )
        self.assertEqual(r_contrat.status_code, 201)
        id_contrat = r_contrat.json()['id_contrat']
        self.assertEqual(self.client.get(reverse('accommodation:contrats')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:contrat_detail', args=[id_contrat])).status_code, 200)

        r_occ = self._post_json(
            reverse('accommodation:ajouter_occupant', args=[id_contrat]),
            {'id_etudiant': self.etudiant2.id_etudiant},
        )
        self.assertEqual(r_occ.status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:ajouter_occupant', args=[id_contrat])).status_code, 200)
        r_occ_err = self._post_json(
            reverse('accommodation:ajouter_occupant', args=[id_contrat]),
            {'id_etudiant': self.etudiant3.id_etudiant},
        )
        self.assertEqual(r_occ_err.status_code, 400)

        r_verif = self._post_json(
            reverse('accommodation:verifications_location'),
            {'id_etudiant': self.etudiant1.id_etudiant, 'methode': 'Share code', 'resultat': 'Valide'},
        )
        self.assertEqual(r_verif.status_code, 201)
        id_verif = r_verif.json()['id_verification']
        self.assertEqual(self.client.get(reverse('accommodation:verifications_location')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:verification_location_detail', args=[id_verif])).status_code, 200)

        r_ech = self._post_json(
            reverse('accommodation:generer_echeances', args=[id_contrat]),
            {'nombre_echeances': 2, 'premiere_date_limite': '2026-09-01'},
        )
        self.assertEqual(r_ech.status_code, 201)
        id_echeance = r_ech.json()['echeances'][0]['id_echeance']
        self.assertEqual(self.client.get(reverse('accommodation:echeances')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:echeance_detail', args=[id_echeance])).status_code, 200)

        r_fac = self._post_json(
            reverse('accommodation:facturer_echeance', args=[id_echeance]),
            {'date_emission': '2026-08-20'},
        )
        self.assertEqual(r_fac.status_code, 201)
        id_facture = r_fac.json()['id_facture']
        self.assertEqual(self.client.get(reverse('accommodation:factures')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:facture_detail', args=[id_facture])).status_code, 200)

        r_pay = self._post_json(
            reverse('accommodation:paiements'),
            {'montant': '1050.00', 'methode': 'virement', 'reference': 'PAY-HTTP-01'},
        )
        self.assertEqual(r_pay.status_code, 201)
        id_pay = r_pay.json()['id_paiement']
        self.assertEqual(self.client.get(reverse('accommodation:paiements')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:paiement_detail', args=[id_pay])).status_code, 200)

        r_aff = self._post_json(
            reverse('accommodation:affecter_paiement'),
            {'id_paiement': id_pay, 'id_facture': id_facture, 'montant_affecte': '1050.00'},
        )
        self.assertEqual(r_aff.status_code, 201)
        self.assertEqual(r_aff.json()['statut_facture'], 'payee')
        self.assertEqual(self.client.get(reverse('accommodation:reglements_factures')).status_code, 200)

        r_caut = self._post_json(
            reverse('accommodation:enregistrer_caution', args=[id_contrat]),
            {'montant_initial': '1500.00', 'date_reception': '2026-08-25'},
        )
        self.assertEqual(r_caut.status_code, 201)
        id_caution = r_caut.json()['id_caution']
        self.assertEqual(self.client.get(reverse('accommodation:cautions')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:caution_detail', args=[id_caution])).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:enregistrer_caution', args=[id_contrat])).status_code, 200)

        r_ded = self._post_json(
            reverse('accommodation:deduction_caution', args=[id_caution]),
            {'montant': '200.00', 'motif': 'Clé perdue', 'date_deduction': '2027-06-02'},
        )
        self.assertEqual(r_ded.status_code, 201)
        self.assertEqual(r_ded.json()['solde'], '1300.00')
        id_ded = r_ded.json()['id_deduction']
        self.assertEqual(self.client.get(reverse('accommodation:deductions')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:deduction_detail', args=[id_ded])).status_code, 200)

        r_remb = self._post_json(
            reverse('accommodation:remboursement_caution', args=[id_caution]),
            {'montant': '1300.00', 'reference': 'RMB-HTTP-01', 'date_remboursement': '2027-06-05'},
        )
        self.assertEqual(r_remb.status_code, 201)
        self.assertEqual(r_remb.json()['statut_caution'], 'soldee')
        id_remb = r_remb.json()['id_remboursement']
        self.assertEqual(self.client.get(reverse('accommodation:remboursements')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:remboursement_detail', args=[id_remb])).status_code, 200)

        r_insp = self._post_json(
            reverse('accommodation:inspections', args=[id_contrat]),
            {'type_inspection': 'entree', 'date_inspection': '2026-09-01', 'elements': [{'nom': 'Mur', 'etat': 'Propre'}]},
        )
        self.assertEqual(r_insp.status_code, 201)
        id_insp = r_insp.json()['id_inspection']
        self.assertEqual(self.client.get(reverse('accommodation:inspections_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:inspection_detail', args=[id_insp])).status_code, 200)

        r_el = self._post_json(
            reverse('accommodation:elements_inventaire'),
            {'id_inspection': id_insp, 'nom': 'Porte', 'etat': 'Bon'},
        )
        self.assertEqual(r_el.status_code, 201)
        id_el = r_el.json()['id_element']
        self.assertEqual(self.client.get(reverse('accommodation:elements_inventaire')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:element_inventaire_detail', args=[id_el])).status_code, 200)

        r_cat = self._post_json(reverse('accommodation:categories_incident'), {'libelle': 'Chauffage'})
        self.assertEqual(r_cat.status_code, 201)
        id_cat = r_cat.json()['id_categorie']
        self.assertEqual(self.client.get(reverse('accommodation:categories_incident')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:categorie_incident_detail', args=[id_cat])).status_code, 200)

        r_tech = self._post_json(
            reverse('accommodation:techniciens'),
            {'nom': 'Brown', 'prenom': 'Tom', 'telephone': '07700900888', 'email': 'tom.brown@housing.london'},
        )
        self.assertEqual(r_tech.status_code, 201)
        id_tech = r_tech.json()['id_technicien']
        self.assertEqual(self.client.get(reverse('accommodation:techniciens')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:technicien_detail', args=[id_tech])).status_code, 200)

        r_dem = self._post_json(
            reverse('accommodation:demandes_maintenance'),
            {
                'id_etudiant': self.etudiant1.id_etudiant,
                'id_categorie': id_cat,
                'id_unite': self.unite.id_unite,
                'description': 'Radiateur froid',
            },
        )
        self.assertEqual(r_dem.status_code, 201)
        id_demande = r_dem.json()['id_demande']
        self.assertEqual(self.client.get(reverse('accommodation:demandes_maintenance')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:demande_maintenance_detail', args=[id_demande])).status_code, 200)

        r_int = self._post_json(
            reverse('accommodation:interventions', args=[id_demande]),
            {'id_technicien': id_tech, 'diagnostic': 'Purge nécessaire', 'duree': 20, 'resoudre': True},
        )
        self.assertEqual(r_int.status_code, 201)
        self.assertEqual(r_int.json()['statut_demande'], 'resolue')
        id_int = r_int.json()['id_intervention']
        self.assertEqual(self.client.get(reverse('accommodation:interventions_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:intervention_detail', args=[id_int])).status_code, 200)

        r_rec = self._post_json(
            reverse('accommodation:reclamations'),
            {'id_etudiant': self.etudiant1.id_etudiant, 'objet': 'Bruit', 'description': 'Ascenseur bruyant'},
        )
        self.assertEqual(r_rec.status_code, 201)
        id_rec = r_rec.json()['id_reclamation']
        self.assertEqual(self.client.get(reverse('accommodation:reclamations')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:reclamation_detail', args=[id_rec])).status_code, 200)

        r_role = self._post_json(reverse('accommodation:roles'), {'nom_role': 'Agent', 'description': 'Agent accueil'})
        self.assertEqual(r_role.status_code, 201)
        id_role = r_role.json()['id_role']
        self.assertEqual(self.client.get(reverse('accommodation:roles')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:role_detail', args=[id_role])).status_code, 200)

        r_usr = self._post_json(
            reverse('accommodation:utilisateurs'),
            {'id_role': id_role, 'email': 'agent@housing.london', 'mot_de_passe': 'AgentPass!2026'},
        )
        self.assertEqual(r_usr.status_code, 201)
        self.assertNotIn('mot_de_passe', r_usr.json())
        id_usr = r_usr.json()['id_utilisateur']
        usr_db = Utilisateur.objects.get(pk=id_usr)
        self.assertTrue(usr_db.check_password('AgentPass!2026'))
        self.assertNotEqual(usr_db.mot_de_passe, 'AgentPass!2026')
        self.assertEqual(self.client.get(reverse('accommodation:utilisateurs')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:utilisateur_detail', args=[id_usr])).status_code, 200)

        r_pers = self._post_json(
            reverse('accommodation:personnel'),
            {
                'id_utilisateur': id_usr,
                'id_technicien': id_tech,
                'nom': 'Brown',
                'prenom': 'Tom',
                'telephone': '07700900888',
                'email': 'tom.brown@housing.london',
                'fonction': 'Agent technique',
            },
        )
        self.assertEqual(r_pers.status_code, 201)
        id_pers = r_pers.json()['id_personnel']
        self.assertEqual(self.client.get(reverse('accommodation:personnel')).status_code, 200)
        self.assertEqual(self.client.get(reverse('accommodation:personnel_detail', args=[id_pers])).status_code, 200)

    def test_patch_mise_a_jour_et_validation(self):
        r_res = self._patch_json(
            reverse('accommodation:residence_detail', args=[self.residence.id_residence]),
            {'nom': 'Camden Residence', 'statut': 'travaux'},
        )
        self.assertEqual(r_res.status_code, 200)
        self.assertEqual(r_res.json()['nom'], 'Camden Residence')
        self.assertEqual(r_res.json()['statut'], 'travaux')

        r_inconnu = self._patch_json(
            reverse('accommodation:residence_detail', args=[self.residence.id_residence]),
            {'champ_inexistant': 'valeur'},
        )
        self.assertEqual(r_inconnu.status_code, 400)

        r_vide = self._patch_json(
            reverse('accommodation:residence_detail', args=[self.residence.id_residence]),
            {},
        )
        self.assertEqual(r_vide.status_code, 400)

        r_statut_invalide = self._patch_json(
            reverse('accommodation:residence_detail', args=[self.residence.id_residence]),
            {'statut': 'inconnu'},
        )
        self.assertEqual(r_statut_invalide.status_code, 400)

        r_unite = self._patch_json(
            reverse('accommodation:unite_detail', args=[self.unite.id_unite]),
            {'statut': 'maintenance'},
        )
        self.assertEqual(r_unite.status_code, 200)
        self.assertEqual(r_unite.json()['statut'], 'maintenance')
        self.assertEqual(HistoriqueStatut.objects.filter(unite_logement=self.unite).count(), 1)

        role = creer_role('Editeur', 'Edition')
        utilisateur = creer_utilisateur(role, 'editeur@housing.london', 'AncienPass!1')
        r_usr_err = self._patch_json(
            reverse('accommodation:utilisateur_detail', args=[utilisateur.id_utilisateur]),
            {'mot_de_passe': '   '},
        )
        self.assertEqual(r_usr_err.status_code, 400)

        r_usr = self._patch_json(
            reverse('accommodation:utilisateur_detail', args=[utilisateur.id_utilisateur]),
            {'mot_de_passe': 'NouveauPass!2', 'statut': 'suspendu'},
        )
        self.assertEqual(r_usr.status_code, 200)
        self.assertNotIn('mot_de_passe', r_usr.json())
        self.assertEqual(r_usr.json()['statut'], 'suspendu')
        utilisateur.refresh_from_db()
        self.assertTrue(utilisateur.mot_de_passe.startswith('pbkdf2_'))
        self.assertTrue(utilisateur.check_password('NouveauPass!2'))
        self.assertFalse(utilisateur.check_password('AncienPass!1'))

        Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 1),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2026, 12, 1),
            statut='confirmee',
        )
        res_attente = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 2),
            date_arrivee=date(2026, 10, 1),
            date_depart=date(2027, 2, 1),
            statut='en_attente',
        )
        r_conflit = self._patch_json(
            reverse('accommodation:reservation_detail', args=[res_attente.id_reservation]),
            {'statut': 'confirmee'},
        )
        self.assertEqual(r_conflit.status_code, 409)

        contrat = Contrat.objects.create(
            reservation=Reservation.objects.filter(statut='confirmee').first(),
            date_creation=date(2026, 7, 3),
            loyer=Decimal('1000.00'),
        )
        caution = enregistrer_caution(contrat, Decimal('1000.00'), date(2026, 8, 1))
        remb = enregistrer_remboursement(caution, Decimal('1000.00'), 'RMB-PATCH-1', date(2026, 8, 2))
        caution.refresh_from_db()
        self.assertEqual(caution.statut, 'soldee')
        r_remb = self._patch_json(
            reverse('accommodation:remboursement_detail', args=[remb.id_remboursement]),
            {'montant': '400.00'},
        )
        self.assertEqual(r_remb.status_code, 200)
        caution.refresh_from_db()
        self.assertEqual(caution.statut, 'partiellement_remboursee')

    def test_delete_succes_et_conflit_protege(self):
        r_block = self.client.delete(reverse('accommodation:etage_detail', args=[self.etage.id_etage]))
        self.assertEqual(r_block.status_code, 409)
        self.assertIn('erreurs', r_block.json())
        self.assertTrue(Etage.objects.filter(pk=self.etage.id_etage).exists())

        eq = Equipement.objects.create(nom='Lave-vaisselle', description='Compact')
        r_del = self.client.delete(reverse('accommodation:equipement_detail', args=[eq.id_equipement]))
        self.assertEqual(r_del.status_code, 200)
        self.assertTrue(r_del.json()['supprime'])
        self.assertFalse(Equipement.objects.filter(pk=eq.id_equipement).exists())

        r_404 = self.client.delete(reverse('accommodation:equipement_detail', args=[eq.id_equipement]))
        self.assertEqual(r_404.status_code, 404)

        historique = changer_statut_unite(self.unite, 'reservee')
        r_405 = self.client.delete(reverse('accommodation:historique_statut_detail', args=[historique.id_historique]))
        self.assertEqual(r_405.status_code, 405)

        res_conf = Reservation.objects.create(
            unite_logement=self.unite,
            date_reservation=date(2026, 7, 10),
            date_arrivee=date(2026, 9, 1),
            date_depart=date(2027, 6, 1),
            statut='confirmee',
        )
        contrat = creer_contrat_depuis_reservation(res_conf, Decimal('1000.00'))
        caution = enregistrer_caution(contrat, Decimal('800.00'), date(2026, 8, 1))
        remb = enregistrer_remboursement(caution, Decimal('800.00'), 'RMB-DEL-1', date(2026, 8, 2))
        caution.refresh_from_db()
        self.assertEqual(caution.statut, 'soldee')
        r_del_remb = self.client.delete(reverse('accommodation:remboursement_detail', args=[remb.id_remboursement]))
        self.assertEqual(r_del_remb.status_code, 200)
        caution.refresh_from_db()
        self.assertEqual(caution.statut, 'detenue')


class PlateformeWebTests(AccommodationBaseTestCase):
    def setUp(self):
        super().setUp()
        self.admin_user = User.objects.create_superuser(
            username='ui_admin',
            email='ui_admin@housing.london',
            password='AdminTestPassword!2026',
        )
        self.client.force_login(self.admin_user)

    def test_acces_non_connecte_et_non_admin_refuse(self):
        self.client.logout()
        r_dash = self.client.get('/')
        self.assertRedirects(r_dash, '/connexion/?next=/')
        r_res_get = self.client.get('/ui/residences/')
        self.assertRedirects(r_res_get, '/connexion/?next=/ui/residences/')
        r_res_post = self.client.post(
            '/ui/residences/nouveau/',
            {
                'nom': 'Blocked House',
                'adresse': '1 Block St',
                'borough': 'Camden',
                'postcode': 'NW1 1AA',
                'telephone': '02070000000',
                'email': 'blocked@housing.london',
                'statut': 'active',
            },
        )
        self.assertRedirects(r_res_post, '/connexion/?next=/ui/residences/nouveau/')
        self.assertFalse(Residence.objects.filter(nom='Blocked House').exists())

        self.assertEqual(self.client.get('/api/').status_code, 401)
        self.assertEqual(self.client.get('/api/residences/').status_code, 401)
        self.assertEqual(
            self.client.post('/api/residences/', data='{}', content_type='application/json').status_code,
            401,
        )

        regular = User.objects.create_user(username='student_user', password='UserPass!2026')
        self.client.force_login(regular)
        self.assertEqual(self.client.get('/').status_code, 403)
        self.assertEqual(self.client.get('/ui/residences/').status_code, 403)
        self.assertEqual(self.client.get('/api/residences/').status_code, 403)

    def test_routes_api_prefixees(self):
        self.assertEqual(reverse('accommodation:accueil'), '/api/')
        self.assertEqual(reverse('accommodation:residences'), '/api/residences/')
        resp = self.client.get('/api/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['application'], 'accommodation')
        self.assertEqual(resp.json()['residences'], 1)

    def test_tableau_de_bord_html(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/html', resp.headers['Content-Type'])
        content = resp.content.decode('utf-8')
        self.assertIn('Dashboard', content)
        self.assertIn('1. Property', content)
        self.assertIn('2. Students &amp; Applications', content)
        self.assertIn('3. Bookings &amp; Finance', content)
        self.assertIn('4. Maintenance &amp; Users', content)
        self.assertIn('/ui/residences/', content)
        self.assertIn('/api/', content)

    def test_connexion_et_deconnexion(self):
        self.client.logout()
        r_get = self.client.get('/connexion/')
        self.assertEqual(r_get.status_code, 200)
        self.assertIn('text/html', r_get.headers['Content-Type'])
        self.assertContains(r_get, 'Sign In')

        r_bad = self.client.post('/connexion/', {'username': 'inconnu', 'password': 'bad'})
        self.assertEqual(r_bad.status_code, 200)
        self.assertContains(r_bad, 'Invalid credentials')

        User.objects.create_user(username='gestionnaire', password='SafePassword!2026', is_staff=True)
        r_ok = self.client.post('/connexion/', {'username': 'gestionnaire', 'password': 'SafePassword!2026'})
        self.assertRedirects(r_ok, '/')

        r_dash = self.client.get('/')
        self.assertContains(r_dash, 'gestionnaire')
        self.assertContains(r_dash, 'Sign Out')

        r_out = self.client.post('/deconnexion/')
        self.assertRedirects(r_out, '/connexion/')

    def test_register_flux_complet(self):
        self.client.logout()
        r_login = self.client.get('/connexion/')
        self.assertContains(r_login, '/register/')

        r_get = self.client.get('/register/')
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, 'Create Account')

        r_mismatch = self.client.post(
            '/register/',
            {
                'username': 'newstudent',
                'email': 'newstudent@ucl.ac.uk',
                'password': 'StrongPassword!2026',
                'password_confirm': 'DifferentPassword!2026',
            },
        )
        self.assertEqual(r_mismatch.status_code, 200)
        self.assertContains(r_mismatch, 'Passwords do not match.')
        self.assertFalse(User.objects.filter(username='newstudent').exists())

        r_weak = self.client.post(
            '/register/',
            {
                'username': 'newstudent',
                'email': 'newstudent@ucl.ac.uk',
                'password': '123',
                'password_confirm': '123',
            },
        )
        self.assertEqual(r_weak.status_code, 200)
        self.assertFalse(User.objects.filter(username='newstudent').exists())

        r_ok = self.client.post(
            '/register/',
            {
                'username': 'newstudent',
                'email': 'newstudent@ucl.ac.uk',
                'password': 'StrongPassword!2026',
                'password_confirm': 'StrongPassword!2026',
            },
        )
        self.assertRedirects(r_ok, '/portal/')
        user = User.objects.get(username='newstudent')
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password('StrongPassword!2026'))

        r_account = self.client.get('/account/')
        self.assertRedirects(r_account, '/portal/')

        r_portal = self.client.get('/portal/')
        self.assertEqual(r_portal.status_code, 200)
        self.assertContains(r_portal, 'Student Portal')
        self.assertContains(r_portal, 'Available Housing')
        self.assertEqual(self.client.get('/portal/housing/').status_code, 200)
        self.assertContains(self.client.get('/portal/housing/'), 'Camden House')
        self.assertEqual(self.client.get('/portal/applications/').status_code, 200)
        self.assertEqual(self.client.get('/portal/contracts/').status_code, 200)
        self.assertEqual(self.client.get('/portal/support/').status_code, 200)
        self.assertEqual(self.client.get('/portal/profile/').status_code, 200)

        r_prof = self.client.post(
            '/portal/profile/',
            {
                'prenom': 'Maya',
                'nom': 'Khan',
                'numero_etudiant': 'UCL9988',
                'telephone': '07700900333',
                'adresse': '22 Gower Street',
                'formation': 'Computer Science',
                'niveau_etude': 'MSc',
                'date_debut_formation': '2026-09-20',
            },
        )
        self.assertRedirects(r_prof, '/portal/profile/')
        etu = Etudiant.objects.get(email='newstudent@ucl.ac.uk')

        r_app = self.client.post(
            '/portal/applications/',
            {
                'date_arrivee': '2026-09-01',
                'duree_souhaitee': '10',
                'budget': '1250.00',
            },
        )
        self.assertRedirects(r_app, '/portal/applications/')
        self.assertEqual(Candidature.objects.filter(etudiant=etu).count(), 1)

        cat = creer_categorie_incident('Electrical')
        r_maint = self.client.post(
            '/portal/support/',
            {
                'form_type': 'maintenance',
                'id_categorie': str(cat.id_categorie),
                'urgence': 'haute',
                'description': 'Light bulb flickers',
            },
        )
        self.assertRedirects(r_maint, '/portal/support/')
        self.assertEqual(DemandeMaintenance.objects.filter(etudiant=etu).count(), 1)

        r_comp = self.client.post(
            '/portal/support/',
            {
                'form_type': 'complaint',
                'objet': 'Noise issue',
                'description': 'Loud music at night',
            },
        )
        self.assertRedirects(r_comp, '/portal/support/')
        self.assertEqual(Reclamation.objects.filter(etudiant=etu).count(), 1)

        self.assertEqual(self.client.get('/ui/residences/').status_code, 403)
        self.assertEqual(self.client.get('/api/residences/').status_code, 403)

        self.client.logout()
        r_dup = self.client.post(
            '/register/',
            {
                'username': 'newstudent',
                'email': 'other@ucl.ac.uk',
                'password': 'StrongPassword!2026',
                'password_confirm': 'StrongPassword!2026',
            },
        )
        self.assertEqual(r_dup.status_code, 200)
        self.assertContains(r_dup, 'already taken')

        r_signin = self.client.post('/connexion/', {'username': 'newstudent', 'password': 'StrongPassword!2026'})
        self.assertRedirects(r_signin, '/portal/')

    def test_ui_database_populate_and_reset(self):
        tools_url = reverse('accommodation:ui_database_tools')
        pop_url = reverse('accommodation:ui_database_populate')
        reset_url = reverse('accommodation:ui_database_reset')

        self.assertEqual(self.client.get(tools_url).status_code, 200)

        r_bad_reset = self.client.post(reset_url, {'confirm': 'wrong'})
        self.assertRedirects(r_bad_reset, tools_url)
        self.assertTrue(Residence.objects.exists())

        r_reset = self.client.post(reset_url, {'confirm': 'RESET'})
        self.assertRedirects(r_reset, tools_url)
        self.assertEqual(Residence.objects.count(), 0)
        self.assertTrue(User.objects.filter(username='ui_admin').exists())

        r_pop = self.client.post(pop_url)
        self.assertRedirects(r_pop, tools_url)
        counts, total = get_database_counts()
        self.assertGreater(total, 50)
        self.assertTrue(all(row['count'] > 0 for row in counts))

        r_dup_pop = self.client.post(pop_url)
        self.assertRedirects(r_dup_pop, tools_url)

        r_reset2 = self.client.post(reset_url, {'confirm': 'RESET'})
        self.assertRedirects(r_reset2, tools_url)
        _, total_after = get_database_counts()
        self.assertEqual(total_after, 0)
        self.assertTrue(User.objects.filter(username='ui_admin').exists())

        regular = User.objects.create_user(username='std_db_test', password='UserPass!2026')
        self.client.force_login(regular)
        self.assertEqual(self.client.get(tools_url).status_code, 403)
        self.assertEqual(self.client.post(pop_url).status_code, 403)
        self.assertEqual(self.client.post(reset_url, {'confirm': 'RESET'}).status_code, 403)

    def test_ui_residences_flux_complet(self):
        r_list = self.client.get('/ui/residences/')
        self.assertEqual(r_list.status_code, 200)
        self.assertContains(r_list, 'Camden House')

        r_search = self.client.get('/ui/residences/', {'q': 'Camden', 'statut': 'active'})
        self.assertEqual(r_search.status_code, 200)
        self.assertContains(r_search, 'Camden House')

        r_empty = self.client.get('/ui/residences/', {'q': 'Inexistante'})
        self.assertEqual(r_empty.status_code, 200)
        self.assertContains(r_empty, 'No records found')

        r_create_get = self.client.get('/ui/residences/nouveau/')
        self.assertEqual(r_create_get.status_code, 200)

        r_create_err = self.client.post('/ui/residences/nouveau/', {'nom': '', 'statut': 'active'})
        self.assertEqual(r_create_err.status_code, 200)
        self.assertContains(r_create_err, 'This field is required.')

        r_create_ok = self.client.post(
            '/ui/residences/nouveau/',
            {
                'nom': 'Hackney Court',
                'adresse': '22 Mare Street',
                'borough': 'Hackney',
                'postcode': 'E8 4SA',
                'telephone': '02079461234',
                'email': 'hackney@housing.london',
                'statut': 'active',
            },
        )
        created = Residence.objects.get(nom='Hackney Court')
        detail_url = reverse('accommodation:ui_residences_detail', args=[created.id_residence])
        self.assertRedirects(r_create_ok, detail_url)

        r_detail = self.client.get(detail_url)
        self.assertEqual(r_detail.status_code, 200)
        self.assertContains(r_detail, 'Hackney Court')
        self.assertContains(r_detail, 'E8 4SA')

        edit_url = reverse('accommodation:ui_residences_edit', args=[created.id_residence])
        r_edit_get = self.client.get(edit_url)
        self.assertEqual(r_edit_get.status_code, 200)
        self.assertContains(r_edit_get, 'Hackney Court')

        r_edit_ok = self.client.post(
            edit_url,
            {
                'nom': 'Hackney Residences',
                'adresse': '22 Mare Street',
                'borough': 'Hackney',
                'postcode': 'E8 4SA',
                'telephone': '02079461234',
                'email': 'hackney@housing.london',
                'statut': 'travaux',
            },
        )
        self.assertRedirects(r_edit_ok, detail_url)
        created.refresh_from_db()
        self.assertEqual(created.nom, 'Hackney Residences')
        self.assertEqual(created.statut, 'travaux')

        delete_url = reverse('accommodation:ui_residences_delete', args=[created.id_residence])
        r_del_get = self.client.get(delete_url)
        self.assertEqual(r_del_get.status_code, 200)
        self.assertContains(r_del_get, 'Hackney Residences')

        r_del_post = self.client.post(delete_url)
        self.assertRedirects(r_del_post, reverse('accommodation:ui_residences_list'))
        self.assertFalse(Residence.objects.filter(pk=created.id_residence).exists())

        self.assertEqual(self.client.get('/ui/residences/99999/').status_code, 404)


    def test_toutes_les_routes_sidebar_ui_200(self):
        urls = [
            '/',
            '/api/',
            '/ui/residences/',
            '/ui/batiments/',
            '/ui/etages/',
            '/ui/types-logement/',
            '/ui/equipements/',
            '/ui/unites/',
            '/ui/tarifs/',
            '/ui/periodes-indisponibilite/',
            '/ui/historiques-statut/',
            '/ui/universites/',
            '/ui/etudiants/',
            '/ui/contacts-urgence/',
            '/ui/garants/',
            '/ui/candidatures/',
            '/ui/preferences/',
            '/ui/documents/',
            '/ui/offres/',
            '/ui/reservations/',
            '/ui/contrats/',
            '/ui/inspections/',
            '/ui/elements-inventaire/',
            '/ui/verifications-location/',
            '/ui/echeances/',
            '/ui/factures/',
            '/ui/paiements/',
            '/ui/reglements-factures/',
            '/ui/cautions/',
            '/ui/deductions/',
            '/ui/remboursements/',
            '/ui/maintenance/categories/',
            '/ui/maintenance/demandes/',
            '/ui/maintenance/techniciens/',
            '/ui/maintenance/interventions/',
            '/ui/reclamations/',
            '/ui/roles/',
            '/ui/utilisateurs/',
            '/ui/personnel/',
        ]
        for url in urls:
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)

    def test_ui_bloc1_statut_unite_historise(self):
        detail_url = reverse('accommodation:ui_unites_detail', args=[self.unite.id_unite])
        self.assertEqual(self.client.get(detail_url).status_code, 200)

        statut_url = reverse('accommodation:ui_unites_statut', args=[self.unite.id_unite])
        resp = self.client.post(statut_url, {'statut': 'maintenance'})
        self.assertRedirects(resp, detail_url)
        self.unite.refresh_from_db()
        self.assertEqual(self.unite.statut, 'maintenance')
        hist = HistoriqueStatut.objects.get(unite_logement=self.unite)
        self.assertEqual(hist.ancien_statut, 'disponible')
        self.assertEqual(hist.nouveau_statut, 'maintenance')

        hist_detail = reverse('accommodation:ui_historiques_statut_detail', args=[hist.id_historique])
        self.assertEqual(self.client.get(hist_detail).status_code, 200)

    def test_ui_bloc2_candidature_et_document(self):
        etu_url = reverse('accommodation:ui_etudiants_detail', args=[self.etudiant1.id_etudiant])
        self.assertEqual(self.client.get(etu_url).status_code, 200)

        doc = creer_document(self.candidature, 'Passeport', 'docs/pass.pdf')
        cand_url = reverse('accommodation:ui_candidatures_detail', args=[self.candidature.id_candidature])
        r_cand = self.client.get(cand_url)
        self.assertEqual(r_cand.status_code, 200)
        self.assertContains(r_cand, 'Passeport')

        verif_url = reverse('accommodation:ui_documents_verifier', args=[doc.id_document])
        r_ver = self.client.post(verif_url, {'statut_verification': 'valide', 'next': cand_url})
        self.assertRedirects(r_ver, cand_url)
        doc.refresh_from_db()
        self.assertEqual(doc.statut_verification, 'valide')

        statut_url = reverse('accommodation:ui_candidatures_statut', args=[self.candidature.id_candidature])
        r_stat = self.client.post(statut_url, {'statut': 'acceptee', 'motif_refus': ''})
        self.assertRedirects(r_stat, cand_url)
        self.candidature.refresh_from_db()
        self.assertEqual(self.candidature.statut, 'acceptee')

    def test_ui_bloc3_flux_offre_contrat_finance_caution(self):
        offre = creer_offre(
            self.candidature,
            self.unite,
            date_expiration=date(2099, 12, 31),
            montant_estime=Decimal('1000.00'),
        )
        offre_url = reverse('accommodation:ui_offres_detail', args=[offre.id_offre])
        self.assertEqual(self.client.get(offre_url).status_code, 200)

        r_acc = self.client.post(
            reverse('accommodation:ui_offres_accepter', args=[offre.id_offre]),
            {'date_arrivee': '2026-09-01', 'date_depart': '2027-06-01'},
        )
        reservation = Reservation.objects.get(offre=offre)
        res_url = reverse('accommodation:ui_reservations_detail', args=[reservation.id_reservation])
        self.assertRedirects(r_acc, res_url)
        self.assertEqual(self.client.get(res_url).status_code, 200)

        r_ct = self.client.post(
            reverse('accommodation:ui_reservations_creer_contrat', args=[reservation.id_reservation]),
            {'loyer': '1000.00', 'periodicite': 'mensuel'},
        )
        contrat = Contrat.objects.get(reservation=reservation)
        ct_url = reverse('accommodation:ui_contrats_detail', args=[contrat.id_contrat])
        self.assertRedirects(r_ct, ct_url)
        self.assertEqual(self.client.get(ct_url).status_code, 200)

        self.client.post(
            reverse('accommodation:ui_contrats_ajouter_occupant', args=[contrat.id_contrat]),
            {'id_etudiant': self.etudiant2.id_etudiant},
        )
        self.assertEqual(contrat.occupants.count(), 2)
        self.client.post(
            reverse('accommodation:ui_contrats_ajouter_occupant', args=[contrat.id_contrat]),
            {'id_etudiant': self.etudiant3.id_etudiant},
        )
        self.assertEqual(contrat.occupants.count(), 2)

        self.client.post(
            reverse('accommodation:ui_contrats_generer_echeances', args=[contrat.id_contrat]),
            {'nombre_echeances': 2, 'premiere_date_limite': '2026-09-01'},
        )
        echeance = contrat.echeances.order_by('date_limite').first()
        ech_url = reverse('accommodation:ui_echeances_detail', args=[echeance.id_echeance])
        self.assertEqual(self.client.get(ech_url).status_code, 200)

        r_fac = self.client.post(
            reverse('accommodation:ui_echeances_facturer', args=[echeance.id_echeance]),
            {'date_emission': '2026-08-25'},
        )
        facture = Facture.objects.get(echeance=echeance)
        fac_url = reverse('accommodation:ui_factures_detail', args=[facture.id_facture])
        self.assertRedirects(r_fac, fac_url)
        self.assertEqual(self.client.get(fac_url).status_code, 200)

        paiement = creer_paiement(Decimal('1000.00'), 'virement', 'PAY-UI-01')
        pay_url = reverse('accommodation:ui_paiements_detail', args=[paiement.id_paiement])
        self.assertEqual(self.client.get(pay_url).status_code, 200)
        self.client.post(
            reverse('accommodation:ui_paiements_affecter', args=[paiement.id_paiement]),
            {'id_facture': facture.id_facture, 'montant_affecte': '1000.00'},
        )
        facture.refresh_from_db()
        self.assertEqual(facture.statut, 'payee')

        reg = ReglementFacture.objects.get(paiement=paiement, facture=facture)
        self.client.post(reverse('accommodation:ui_reglements_factures_delete', args=[reg.pk]))
        facture.refresh_from_db()
        echeance.refresh_from_db()
        self.assertEqual(facture.statut, 'emise')
        self.assertEqual(echeance.statut, 'facturee')

        caution = enregistrer_caution(contrat, Decimal('1200.00'))
        self.assertEqual(self.client.get(reverse('accommodation:ui_cautions_detail', args=[caution.id_caution])).status_code, 200)
        insp = creer_inspection(contrat, 'entree')
        self.assertEqual(self.client.get(reverse('accommodation:ui_inspections_detail', args=[insp.id_inspection])).status_code, 200)

    def test_ui_bloc4_maintenance_et_utilisateur_mot_de_passe_cache(self):
        cat = creer_categorie_incident('Plomberie')
        tech = creer_technicien('Smith', 'Ben', '07700900111', 'ben.smith@housing.london')
        demande = creer_demande_maintenance(self.etudiant1, cat, 'Fuite lavabo', unite_logement=self.unite)
        dem_url = reverse('accommodation:ui_demandes_maintenance_detail', args=[demande.id_demande])
        self.assertEqual(self.client.get(dem_url).status_code, 200)

        r_int = self.client.post(
            reverse('accommodation:ui_demandes_ajouter_intervention', args=[demande.id_demande]),
            {'id_technicien': tech.id_technicien, 'duree': 45, 'diagnostic': 'Joint usé', 'resoudre': '1'},
        )
        self.assertRedirects(r_int, dem_url)
        demande.refresh_from_db()
        self.assertEqual(demande.statut, 'resolue')
        self.assertEqual(self.client.get(reverse('accommodation:ui_techniciens_detail', args=[tech.id_technicien])).status_code, 200)

        role = creer_role('Gestionnaire', 'Accès complet')
        r_usr_create = self.client.post(
            reverse('accommodation:ui_utilisateurs_create'),
            {
                'role': role.id_role,
                'email': 'secure.user@housing.london',
                'mot_de_passe': 'UltraSecret!2026',
                'statut': 'actif',
            },
        )
        usr = Utilisateur.objects.get(email='secure.user@housing.london')
        usr_url = reverse('accommodation:ui_utilisateurs_detail', args=[usr.id_utilisateur])
        self.assertRedirects(r_usr_create, usr_url)
        self.assertTrue(usr.check_password('UltraSecret!2026'))
        old_hash = usr.mot_de_passe

        r_list = self.client.get(reverse('accommodation:ui_utilisateurs_list'))
        r_det = self.client.get(usr_url)
        self.assertNotContains(r_list, 'UltraSecret!2026')
        self.assertNotContains(r_list, old_hash)
        self.assertNotContains(r_det, 'UltraSecret!2026')
        self.assertNotContains(r_det, old_hash)

        edit_url = reverse('accommodation:ui_utilisateurs_edit', args=[usr.id_utilisateur])
        self.client.post(
            edit_url,
            {
                'role': role.id_role,
                'email': 'secure.user@housing.london',
                'mot_de_passe': '',
                'statut': 'inactif',
            },
        )
        usr.refresh_from_db()
        self.assertEqual(usr.mot_de_passe, old_hash)
        self.assertEqual(usr.statut, 'inactif')

        self.client.post(
            edit_url,
            {
                'role': role.id_role,
                'email': 'secure.user@housing.london',
                'mot_de_passe': 'NewSecret!2027',
                'statut': 'actif',
            },
        )
        usr.refresh_from_db()
        self.assertNotEqual(usr.mot_de_passe, old_hash)
        self.assertTrue(usr.check_password('NewSecret!2027'))
