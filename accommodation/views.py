from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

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
    creer_caution,
    creer_contact_urgence,
    creer_contrat,
    creer_contrat_depuis_reservation,
    creer_demande_maintenance,
    creer_document,
    creer_echeance,
    creer_element_inventaire,
    creer_equipement,
    creer_etage,
    creer_etudiant,
    creer_facture,
    creer_garant,
    creer_inspection,
    creer_intervention,
    creer_offre,
    creer_paiement,
    creer_periode_indisponibilite,
    creer_personnel,
    creer_reclamation,
    creer_reservation,
    creer_residence,
    creer_role,
    creer_tarif,
    creer_technicien,
    creer_type_logement,
    creer_unite_logement,
    creer_universite,
    creer_utilisateur,
    creer_verification_location,
    enregistrer_caution,
    enregistrer_remboursement,
    facturer_echeance,
    generer_echeances,
    get_database_counts,
    get_student_for_user,
    get_student_portal_summary,
    modifier_instance,
    populate_test_database,
    register_user,
    reset_test_database,
    supprimer_instance,
    upsert_student_profile,
)
from .tools import (
    parse_bool,
    parse_decimal,
    parse_int,
    parse_iso_date,
    parse_iso_datetime,
    parse_json_body,
    parse_non_negative_int,
    parse_positive_int,
    serialize_date,
    serialize_datetime,
    serialize_decimal,
)


class _NotFoundError(Exception):
    pass


def _validation_error_response(exc, status=400):
    detail = exc.message_dict if hasattr(exc, 'message_dict') else {'detail': exc.messages}
    return JsonResponse({'erreurs': detail}, status=status)


def staff_required(func):
    @login_required
    @wraps(func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied('Administrator access required.')
        return func(request, *args, **kwargs)

    return wrapper


def _api_view(*allowed_methods):
    def decorator(func):
        @wraps(func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return JsonResponse({'erreurs': {'auth': 'Authentication required.'}}, status=401)
            if not request.user.is_staff:
                return JsonResponse({'erreurs': {'auth': 'Administrator access required.'}}, status=403)
            if request.method not in allowed_methods:
                resp = JsonResponse(
                    {'erreurs': {'methode': f'Method {request.method} not allowed.'}},
                    status=405,
                )
                resp['Allow'] = ', '.join(allowed_methods)
                return resp
            try:
                return func(request, *args, **kwargs)
            except _NotFoundError as exc:
                return JsonResponse({'erreurs': {'detail': str(exc)}}, status=404)
            except ConflitMetierError as exc:
                return _validation_error_response(exc, status=409)
            except ValidationError as exc:
                return _validation_error_response(exc, status=400)

        return wrapper

    return decorator


def _get_or_404(model, pk, queryset=None):
    qs = queryset if queryset is not None else model.objects
    obj = qs.filter(pk=pk).first()
    if obj is None:
        raise _NotFoundError(f'{model._meta.verbose_name} introuvable (id={pk}).')
    return obj


def _resolve_fk(model, value, field_name, required=True):
    if value is None or value == '':
        if required:
            raise ValidationError({field_name: f'Champ requis : {field_name}.'})
        return None
    pk = parse_positive_int(value, field_name)
    return _get_or_404(model, pk)


def _resolve_fk_list(model, values, field_name):
    if not values:
        return []
    if not isinstance(values, list):
        raise ValidationError({field_name: f'Une liste est attendue pour {field_name}.'})
    return [_resolve_fk(model, item, field_name, required=True) for item in values]


def _optional_date(payload, field_name):
    return parse_iso_date(payload[field_name], field_name) if payload.get(field_name) else None


def _optional_datetime(payload, field_name):
    return parse_iso_datetime(payload[field_name], field_name) if payload.get(field_name) else None


def _parse_bool_strict(value, field_name):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ('true', '1', 'oui', 'yes'):
            return True
        if lowered in ('false', '0', 'non', 'no'):
            return False
    raise ValidationError({field_name: f'Booléen invalide pour {field_name}.'})


def _str_val(field_name):
    def parser(value):
        if not isinstance(value, str):
            raise ValidationError({field_name: f'Chaîne de caractères attendue pour {field_name}.'})
        return value

    return parser


def _bool_val(field_name):
    return lambda v: _parse_bool_strict(v, field_name)


def _dec_val(field_name):
    return lambda v: parse_decimal(v, field_name)


def _pos_int_val(field_name):
    return lambda v: parse_positive_int(v, field_name)


def _non_neg_int_val(field_name):
    return lambda v: parse_non_negative_int(v, field_name)


def _int_val(field_name):
    return lambda v: parse_int(v, field_name)


def _date_val(field_name, optional=False):
    if optional:
        return lambda v: None if v in (None, '') else parse_iso_date(v, field_name)
    return lambda v: parse_iso_date(v, field_name)


def _dt_val(field_name, optional=False):
    if optional:
        return lambda v: None if v in (None, '') else parse_iso_datetime(v, field_name)
    return lambda v: parse_iso_datetime(v, field_name)


def _fk_val(model, field_name, required=True):
    return lambda v: _resolve_fk(model, v, field_name, required=required)


def _fk_list_val(model, field_name):
    return lambda v: _resolve_fk_list(model, v, field_name)


def _parse_patch_payload(request, field_specs):
    payload = parse_json_body(request)
    if not payload:
        raise ValidationError('Aucune donnée fournie pour la mise à jour.')
    champs = {}
    for key, value in payload.items():
        if key not in field_specs:
            raise ValidationError({key: f'Champ inconnu ou non modifiable : {key}.'})
        attr, parser = field_specs[key]
        champs[attr] = parser(value)
    return champs


def _handle_detail(
    request,
    model,
    pk,
    serializer,
    field_specs,
    queryset=None,
    conflict_message='A conflicting record already exists.',
):
    instance = _get_or_404(model, pk, queryset)
    if request.method == 'GET':
        return JsonResponse(serializer(instance))
    if request.method == 'PATCH':
        champs = _parse_patch_payload(request, field_specs)
        instance = modifier_instance(instance, champs, conflict_message=conflict_message)
        return JsonResponse(serializer(instance))
    supprimer_instance(instance)
    return JsonResponse({'supprime': True, 'id': pk})


def _serialize_residence(r):
    return {
        'id_residence': r.id_residence,
        'nom': r.nom,
        'adresse': r.adresse,
        'borough': r.borough,
        'postcode': r.postcode,
        'telephone': r.telephone,
        'email': r.email,
        'statut': r.statut,
    }


def _serialize_batiment(b):
    return {
        'id_batiment': b.id_batiment,
        'id_residence': b.residence_id,
        'residence': b.residence.nom,
        'nom': b.nom,
        'adresse': b.adresse,
    }


def _serialize_etage(e):
    return {
        'id_etage': e.id_etage,
        'id_batiment': e.batiment_id,
        'batiment': e.batiment.nom,
        'numero': e.numero,
    }


def _serialize_type_logement(t):
    return {
        'id_type': t.id_type,
        'libelle': t.libelle,
        'capacite_max': t.capacite_max,
    }


def _serialize_equipement(e):
    return {
        'id_equipement': e.id_equipement,
        'nom': e.nom,
        'description': e.description,
    }


def _serialize_unite(u):
    return {
        'id_unite': u.id_unite,
        'id_etage': u.etage_id,
        'id_type': u.type_logement_id,
        'numero': u.numero,
        'type_logement': u.type_logement.libelle,
        'residence': u.etage.batiment.residence.nom,
        'capacite': u.capacite,
        'superficie': serialize_decimal(u.superficie),
        'salle_bain_privee': u.salle_bain_privee,
        'mobilier': u.mobilier,
        'accessibilite': u.accessibilite,
        'description': u.description,
        'statut': u.statut,
        'equipements': list(u.equipements.values_list('id_equipement', flat=True)),
    }


def _serialize_tarif(t):
    return {
        'id_tarif': t.id_tarif,
        'id_residence': t.residence_id,
        'residence': t.residence.nom,
        'montant': serialize_decimal(t.montant),
        'periodicite': t.periodicite,
        'date_debut': serialize_date(t.date_debut),
        'date_fin': serialize_date(t.date_fin),
        'charges_incluses': t.charges_incluses,
    }


def _serialize_periode(p):
    return {
        'id_periode': p.id_periode,
        'id_unite': p.unite_logement_id,
        'date_debut': serialize_date(p.date_debut),
        'date_fin': serialize_date(p.date_fin),
        'motif': p.motif,
    }


def _serialize_historique(h):
    return {
        'id_historique': h.id_historique,
        'id_unite': h.unite_logement_id,
        'ancien_statut': h.ancien_statut,
        'nouveau_statut': h.nouveau_statut,
        'date_changement': serialize_datetime(h.date_changement),
    }


def _serialize_universite(u):
    return {
        'id_universite': u.id_universite,
        'nom': u.nom,
        'adresse': u.adresse,
        'site_web': u.site_web,
    }


def _serialize_etudiant(e):
    return {
        'id_etudiant': e.id_etudiant,
        'id_universite': e.universite_id,
        'nom': e.nom,
        'prenom': e.prenom,
        'email': e.email,
        'telephone': e.telephone,
        'adresse': e.adresse,
        'numero_etudiant': e.numero_etudiant,
        'formation': e.formation,
        'niveau_etude': e.niveau_etude,
        'date_debut_formation': serialize_date(e.date_debut_formation),
    }


def _serialize_contact(c):
    return {
        'id_contact': c.id_contact,
        'id_etudiant': c.etudiant_id,
        'nom': c.nom,
        'prenom': c.prenom,
        'telephone': c.telephone,
        'relation': c.relation,
    }


def _serialize_garant(g):
    return {
        'id_garant': g.id_garant,
        'nom': g.nom,
        'prenom': g.prenom,
        'relation': g.relation,
        'adresse': g.adresse,
        'telephone': g.telephone,
        'email': g.email,
        'statut_verification': g.statut_verification,
    }


def _serialize_candidature(c):
    return {
        'id_candidature': c.id_candidature,
        'id_etudiant': c.etudiant_id,
        'garants': list(c.garants.values_list('id_garant', flat=True)),
        'date_soumission': serialize_date(c.date_soumission),
        'date_arrivee': serialize_date(c.date_arrivee),
        'duree_souhaitee': c.duree_souhaitee,
        'budget': serialize_decimal(c.budget),
        'statut': c.statut,
        'date_decision': serialize_date(c.date_decision),
        'motif_refus': c.motif_refus,
    }


def _serialize_preference(p):
    return {
        'id_preference': p.id_preference,
        'id_candidature': p.candidature_id,
        'id_type': p.type_logement_id,
        'rang': p.rang,
        'borough_souhaite': p.borough_souhaite,
        'budget_max': serialize_decimal(p.budget_max),
    }


def _serialize_document(d):
    return {
        'id_document': d.id_document,
        'id_candidature': d.candidature_id,
        'type_document': d.type_document,
        'chemin_fichier': d.chemin_fichier,
        'date_upload': serialize_datetime(d.date_upload),
        'statut_verification': d.statut_verification,
    }


def _serialize_offre(o):
    return {
        'id_offre': o.id_offre,
        'id_candidature': o.candidature_id,
        'id_unite': o.unite_logement_id,
        'date_offre': serialize_date(o.date_offre),
        'date_expiration': serialize_date(o.date_expiration),
        'montant_estime': serialize_decimal(o.montant_estime),
        'statut': o.statut,
    }


def _serialize_reservation(r):
    return {
        'id_reservation': r.id_reservation,
        'id_offre': r.offre_id,
        'id_unite': r.unite_logement_id,
        'date_reservation': serialize_date(r.date_reservation),
        'date_arrivee': serialize_date(r.date_arrivee),
        'date_depart': serialize_date(r.date_depart),
        'statut': r.statut,
    }


def _serialize_contrat(c):
    return {
        'id_contrat': c.id_contrat,
        'id_reservation': c.reservation_id,
        'occupants': list(c.occupants.values_list('id_etudiant', flat=True)),
        'date_creation': serialize_date(c.date_creation),
        'date_envoi': serialize_date(c.date_envoi),
        'date_acceptation': serialize_date(c.date_acceptation),
        'version': c.version,
        'statut': c.statut,
        'loyer': serialize_decimal(c.loyer),
        'periodicite': c.periodicite,
    }


def _serialize_element(e):
    return {
        'id_element': e.id_element,
        'id_inspection': e.inspection_id,
        'nom': e.nom,
        'etat': e.etat,
        'commentaire': e.commentaire,
    }


def _serialize_inspection(i):
    return {
        'id_inspection': i.id_inspection,
        'id_contrat': i.contrat_id,
        'date_inspection': serialize_date(i.date_inspection),
        'type_inspection': i.type_inspection,
        'observations': i.observations,
        'nombre_elements': i.elements.count(),
    }


def _serialize_verification(v):
    return {
        'id_verification': v.id_verification,
        'id_etudiant': v.etudiant_id,
        'date_verification': serialize_date(v.date_verification),
        'methode': v.methode,
        'resultat': v.resultat,
    }


def _serialize_echeance(e):
    return {
        'id_echeance': e.id_echeance,
        'id_contrat': e.contrat_id,
        'montant_du': serialize_decimal(e.montant_du),
        'date_limite': serialize_date(e.date_limite),
        'periode_couverte': e.periode_couverte,
        'statut': e.statut,
    }


def _serialize_facture(f):
    return {
        'id_facture': f.id_facture,
        'id_echeance': f.echeance_id,
        'date_emission': serialize_date(f.date_emission),
        'montant_total': serialize_decimal(f.montant_total),
        'statut': f.statut,
    }


def _serialize_paiement(p):
    return {
        'id_paiement': p.id_paiement,
        'date_paiement': serialize_date(p.date_paiement),
        'montant': serialize_decimal(p.montant),
        'methode': p.methode,
        'reference': p.reference,
        'statut': p.statut,
    }


def _serialize_reglement(r):
    return {
        'id': r.pk,
        'id_paiement': r.paiement_id,
        'id_facture': r.facture_id,
        'montant_affecte': serialize_decimal(r.montant_affecte),
    }


def _serialize_caution(c):
    return {
        'id_caution': c.id_caution,
        'id_contrat': c.contrat_id,
        'montant_initial': serialize_decimal(c.montant_initial),
        'date_reception': serialize_date(c.date_reception),
        'statut': c.statut,
        'solde': serialize_decimal(calculer_solde_caution(c)),
    }


def _serialize_deduction(d):
    return {
        'id_deduction': d.id_deduction,
        'id_caution': d.caution_id,
        'montant': serialize_decimal(d.montant),
        'motif': d.motif,
        'date_deduction': serialize_date(d.date_deduction),
    }


def _serialize_remboursement(r):
    return {
        'id_remboursement': r.id_remboursement,
        'id_caution': r.caution_id,
        'montant': serialize_decimal(r.montant),
        'date_remboursement': serialize_date(r.date_remboursement),
        'reference': r.reference,
    }


def _serialize_categorie(c):
    return {
        'id_categorie': c.id_categorie,
        'libelle': c.libelle,
        'description': c.description,
    }


def _serialize_demande(d):
    return {
        'id_demande': d.id_demande,
        'id_etudiant': d.etudiant_id,
        'id_categorie': d.categorie_id,
        'id_unite': d.unite_logement_id,
        'date_creation': serialize_datetime(d.date_creation),
        'description': d.description,
        'urgence': d.urgence,
        'statut': d.statut,
        'date_resolution': serialize_datetime(d.date_resolution),
    }


def _serialize_technicien(t):
    return {
        'id_technicien': t.id_technicien,
        'nom': t.nom,
        'prenom': t.prenom,
        'telephone': t.telephone,
        'email': t.email,
    }


def _serialize_intervention(i):
    return {
        'id_intervention': i.id_intervention,
        'id_demande': i.demande_id,
        'id_technicien': i.technicien_id,
        'date_intervention': serialize_datetime(i.date_intervention),
        'diagnostic': i.diagnostic,
        'travail_effectue': i.travail_effectue,
        'duree': i.duree,
        'observations': i.observations,
    }


def _serialize_reclamation(r):
    return {
        'id_reclamation': r.id_reclamation,
        'id_etudiant': r.etudiant_id,
        'date_creation': serialize_datetime(r.date_creation),
        'objet': r.objet,
        'description': r.description,
        'statut': r.statut,
        'reponse': r.reponse,
    }


def _serialize_role(r):
    return {
        'id_role': r.id_role,
        'nom_role': r.nom_role,
        'description': r.description,
    }


def _serialize_utilisateur(u):
    return {
        'id_utilisateur': u.id_utilisateur,
        'id_role': u.role_id,
        'role': u.role.nom_role,
        'email': u.email,
        'date_creation': serialize_datetime(u.date_creation),
        'statut': u.statut,
    }


def _serialize_personnel(p):
    return {
        'id_personnel': p.id_personnel,
        'id_utilisateur': p.utilisateur_id,
        'id_technicien': p.technicien_id,
        'nom': p.nom,
        'prenom': p.prenom,
        'telephone': p.telephone,
        'email': p.email,
        'fonction': p.fonction,
    }


@_api_view('GET')
def accueil(request):
    return JsonResponse({
        'application': 'accommodation',
        'residences': Residence.objects.count(),
        'unites': UniteLogement.objects.count(),
        'etudiants': Etudiant.objects.count(),
        'candidatures': Candidature.objects.count(),
        'reservations': Reservation.objects.count(),
        'contrats': Contrat.objects.count(),
        'demandes_maintenance': DemandeMaintenance.objects.count(),
    })


@_api_view('GET', 'POST')
def residences_view(request):
    if request.method == 'GET':
        return JsonResponse({'residences': [_serialize_residence(r) for r in Residence.objects.order_by('id_residence')]})
    payload = parse_json_body(request)
    residence = creer_residence(
        nom=payload.get('nom', ''),
        adresse=payload.get('adresse', ''),
        borough=payload.get('borough', ''),
        postcode=payload.get('postcode', ''),
        telephone=payload.get('telephone', ''),
        email=payload.get('email', ''),
        statut=payload.get('statut', 'active'),
    )
    return JsonResponse(_serialize_residence(residence), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def residence_detail_view(request, id_residence):
    return _handle_detail(
        request,
        Residence,
        id_residence,
        _serialize_residence,
        {
            'nom': ('nom', _str_val('nom')),
            'adresse': ('adresse', _str_val('adresse')),
            'borough': ('borough', _str_val('borough')),
            'postcode': ('postcode', _str_val('postcode')),
            'telephone': ('telephone', _str_val('telephone')),
            'email': ('email', _str_val('email')),
            'statut': ('statut', _str_val('statut')),
        },
    )


@_api_view('GET', 'POST')
def batiments_view(request):
    if request.method == 'GET':
        qs = Batiment.objects.select_related('residence').order_by('id_batiment')
        if request.GET.get('residence'):
            qs = qs.filter(residence_id=parse_positive_int(request.GET['residence'], 'residence'))
        return JsonResponse({'batiments': [_serialize_batiment(b) for b in qs]})
    payload = parse_json_body(request)
    residence = _resolve_fk(Residence, payload.get('id_residence'), 'id_residence')
    batiment = creer_batiment(residence, payload.get('nom', ''), payload.get('adresse', ''))
    return JsonResponse(_serialize_batiment(batiment), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def batiment_detail_view(request, id_batiment):
    qs = Batiment.objects.select_related('residence')
    return _handle_detail(
        request,
        Batiment,
        id_batiment,
        _serialize_batiment,
        {
            'id_residence': ('residence', _fk_val(Residence, 'id_residence')),
            'nom': ('nom', _str_val('nom')),
            'adresse': ('adresse', _str_val('adresse')),
        },
        queryset=qs,
    )


@_api_view('GET', 'POST')
def etages_view(request):
    if request.method == 'GET':
        qs = Etage.objects.select_related('batiment').order_by('id_etage')
        if request.GET.get('batiment'):
            qs = qs.filter(batiment_id=parse_positive_int(request.GET['batiment'], 'batiment'))
        return JsonResponse({'etages': [_serialize_etage(e) for e in qs]})
    payload = parse_json_body(request)
    batiment = _resolve_fk(Batiment, payload.get('id_batiment'), 'id_batiment')
    etage = creer_etage(batiment, parse_int(payload.get('numero'), 'numero'))
    return JsonResponse(_serialize_etage(etage), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def etage_detail_view(request, id_etage):
    qs = Etage.objects.select_related('batiment')
    return _handle_detail(
        request,
        Etage,
        id_etage,
        _serialize_etage,
        {
            'id_batiment': ('batiment', _fk_val(Batiment, 'id_batiment')),
            'numero': ('numero', _int_val('numero')),
        },
        queryset=qs,
    )


@_api_view('GET', 'POST')
def types_logement_view(request):
    if request.method == 'GET':
        return JsonResponse({'types_logement': [_serialize_type_logement(t) for t in TypeLogement.objects.order_by('id_type')]})
    payload = parse_json_body(request)
    type_logement = creer_type_logement(
        libelle=payload.get('libelle', ''),
        capacite_max=parse_positive_int(payload.get('capacite_max'), 'capacite_max'),
    )
    return JsonResponse(_serialize_type_logement(type_logement), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def type_logement_detail_view(request, id_type):
    return _handle_detail(
        request,
        TypeLogement,
        id_type,
        _serialize_type_logement,
        {
            'libelle': ('libelle', _str_val('libelle')),
            'capacite_max': ('capacite_max', _pos_int_val('capacite_max')),
        },
        conflict_message='An accommodation type with this label already exists.',
    )


@_api_view('GET', 'POST')
def equipements_view(request):
    if request.method == 'GET':
        return JsonResponse({'equipements': [_serialize_equipement(e) for e in Equipement.objects.order_by('id_equipement')]})
    payload = parse_json_body(request)
    equipement = creer_equipement(payload.get('nom', ''), payload.get('description', ''))
    return JsonResponse(_serialize_equipement(equipement), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def equipement_detail_view(request, id_equipement):
    return _handle_detail(
        request,
        Equipement,
        id_equipement,
        _serialize_equipement,
        {
            'nom': ('nom', _str_val('nom')),
            'description': ('description', _str_val('description')),
        },
        conflict_message='An amenity with this name already exists.',
    )


@_api_view('GET', 'POST')
def unites_view(request):
    if request.method == 'GET':
        qs = UniteLogement.objects.select_related('etage__batiment__residence', 'type_logement').order_by('id_unite')
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        if request.GET.get('residence'):
            qs = qs.filter(etage__batiment__residence_id=parse_positive_int(request.GET['residence'], 'residence'))
        return JsonResponse({'unites': [_serialize_unite(u) for u in qs]})
    payload = parse_json_body(request)
    etage = _resolve_fk(Etage, payload.get('id_etage'), 'id_etage')
    type_logement = _resolve_fk(TypeLogement, payload.get('id_type'), 'id_type')
    equipements = _resolve_fk_list(Equipement, payload.get('equipements'), 'equipements')
    unite = creer_unite_logement(
        etage=etage,
        type_logement=type_logement,
        numero=payload.get('numero', ''),
        capacite=parse_positive_int(payload.get('capacite'), 'capacite'),
        superficie=parse_decimal(payload.get('superficie'), 'superficie'),
        salle_bain_privee=parse_bool(payload.get('salle_bain_privee'), False),
        mobilier=payload.get('mobilier', ''),
        accessibilite=parse_bool(payload.get('accessibilite'), False),
        description=payload.get('description', ''),
        statut=payload.get('statut', 'disponible'),
        equipements=equipements,
    )
    return JsonResponse(_serialize_unite(unite), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def unite_detail_view(request, id_unite):
    qs = UniteLogement.objects.select_related('etage__batiment__residence', 'type_logement')
    return _handle_detail(
        request,
        UniteLogement,
        id_unite,
        _serialize_unite,
        {
            'id_etage': ('etage', _fk_val(Etage, 'id_etage')),
            'id_type': ('type_logement', _fk_val(TypeLogement, 'id_type')),
            'numero': ('numero', _str_val('numero')),
            'capacite': ('capacite', _pos_int_val('capacite')),
            'superficie': ('superficie', _dec_val('superficie')),
            'salle_bain_privee': ('salle_bain_privee', _bool_val('salle_bain_privee')),
            'mobilier': ('mobilier', _str_val('mobilier')),
            'accessibilite': ('accessibilite', _bool_val('accessibilite')),
            'description': ('description', _str_val('description')),
            'statut': ('statut', _str_val('statut')),
            'equipements': ('equipements', _fk_list_val(Equipement, 'equipements')),
        },
        queryset=qs,
    )


@_api_view('POST')
def unite_statut_view(request, id_unite):
    unite = _get_or_404(UniteLogement, id_unite)
    payload = parse_json_body(request)
    historique = changer_statut_unite(
        unite,
        payload.get('statut', ''),
        date_changement=_optional_datetime(payload, 'date_changement'),
    )
    return JsonResponse(_serialize_historique(historique))


@_api_view('GET', 'POST')
def tarifs_view(request):
    if request.method == 'GET':
        qs = Tarif.objects.select_related('residence').order_by('id_tarif')
        if request.GET.get('residence'):
            qs = qs.filter(residence_id=parse_positive_int(request.GET['residence'], 'residence'))
        return JsonResponse({'tarifs': [_serialize_tarif(t) for t in qs]})
    payload = parse_json_body(request)
    residence = _resolve_fk(Residence, payload.get('id_residence'), 'id_residence')
    tarif = creer_tarif(
        residence=residence,
        montant=parse_decimal(payload.get('montant'), 'montant'),
        date_debut=parse_iso_date(payload.get('date_debut'), 'date_debut'),
        periodicite=payload.get('periodicite', 'mensuel'),
        date_fin=_optional_date(payload, 'date_fin'),
        charges_incluses=parse_bool(payload.get('charges_incluses'), False),
    )
    return JsonResponse(_serialize_tarif(tarif), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def tarif_detail_view(request, id_tarif):
    qs = Tarif.objects.select_related('residence')
    return _handle_detail(
        request,
        Tarif,
        id_tarif,
        _serialize_tarif,
        {
            'id_residence': ('residence', _fk_val(Residence, 'id_residence')),
            'montant': ('montant', _dec_val('montant')),
            'periodicite': ('periodicite', _str_val('periodicite')),
            'date_debut': ('date_debut', _date_val('date_debut')),
            'date_fin': ('date_fin', _date_val('date_fin', optional=True)),
            'charges_incluses': ('charges_incluses', _bool_val('charges_incluses')),
        },
        queryset=qs,
    )


@_api_view('GET', 'POST')
def periodes_indisponibilite_view(request):
    if request.method == 'GET':
        qs = PeriodeIndisponibilite.objects.order_by('id_periode')
        if request.GET.get('unite'):
            qs = qs.filter(unite_logement_id=parse_positive_int(request.GET['unite'], 'unite'))
        return JsonResponse({'periodes_indisponibilite': [_serialize_periode(p) for p in qs]})
    payload = parse_json_body(request)
    unite = _resolve_fk(UniteLogement, payload.get('id_unite'), 'id_unite')
    periode = creer_periode_indisponibilite(
        unite_logement=unite,
        date_debut=parse_iso_date(payload.get('date_debut'), 'date_debut'),
        date_fin=parse_iso_date(payload.get('date_fin'), 'date_fin'),
        motif=payload.get('motif', ''),
    )
    return JsonResponse(_serialize_periode(periode), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def periode_indisponibilite_detail_view(request, id_periode):
    return _handle_detail(
        request,
        PeriodeIndisponibilite,
        id_periode,
        _serialize_periode,
        {
            'id_unite': ('unite_logement', _fk_val(UniteLogement, 'id_unite')),
            'date_debut': ('date_debut', _date_val('date_debut')),
            'date_fin': ('date_fin', _date_val('date_fin')),
            'motif': ('motif', _str_val('motif')),
        },
    )


@_api_view('GET')
def historiques_statut_view(request):
    qs = HistoriqueStatut.objects.order_by('id_historique')
    if request.GET.get('unite'):
        qs = qs.filter(unite_logement_id=parse_positive_int(request.GET['unite'], 'unite'))
    return JsonResponse({'historiques_statut': [_serialize_historique(h) for h in qs]})


@_api_view('GET')
def historique_statut_detail_view(request, id_historique):
    return JsonResponse(_serialize_historique(_get_or_404(HistoriqueStatut, id_historique)))


@_api_view('GET', 'POST')
def universites_view(request):
    if request.method == 'GET':
        return JsonResponse({'universites': [_serialize_universite(u) for u in Universite.objects.order_by('id_universite')]})
    payload = parse_json_body(request)
    universite = creer_universite(payload.get('nom', ''), payload.get('adresse', ''), payload.get('site_web', ''))
    return JsonResponse(_serialize_universite(universite), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def universite_detail_view(request, id_universite):
    return _handle_detail(
        request,
        Universite,
        id_universite,
        _serialize_universite,
        {
            'nom': ('nom', _str_val('nom')),
            'adresse': ('adresse', _str_val('adresse')),
            'site_web': ('site_web', _str_val('site_web')),
        },
        conflict_message='A university with this name already exists.',
    )


@_api_view('GET', 'POST')
def etudiants_view(request):
    if request.method == 'GET':
        qs = Etudiant.objects.order_by('id_etudiant')
        if request.GET.get('universite'):
            qs = qs.filter(universite_id=parse_positive_int(request.GET['universite'], 'universite'))
        return JsonResponse({'etudiants': [_serialize_etudiant(e) for e in qs]})
    payload = parse_json_body(request)
    universite = _resolve_fk(Universite, payload.get('id_universite'), 'id_universite', required=False)
    etudiant = creer_etudiant(
        nom=payload.get('nom', ''),
        prenom=payload.get('prenom', ''),
        email=payload.get('email', ''),
        telephone=payload.get('telephone', ''),
        adresse=payload.get('adresse', ''),
        numero_etudiant=payload.get('numero_etudiant', ''),
        formation=payload.get('formation', ''),
        niveau_etude=payload.get('niveau_etude', ''),
        date_debut_formation=parse_iso_date(payload.get('date_debut_formation'), 'date_debut_formation'),
        universite=universite,
    )
    return JsonResponse(_serialize_etudiant(etudiant), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def etudiant_detail_view(request, id_etudiant):
    return _handle_detail(
        request,
        Etudiant,
        id_etudiant,
        _serialize_etudiant,
        {
            'id_universite': ('universite', _fk_val(Universite, 'id_universite', required=False)),
            'nom': ('nom', _str_val('nom')),
            'prenom': ('prenom', _str_val('prenom')),
            'email': ('email', _str_val('email')),
            'telephone': ('telephone', _str_val('telephone')),
            'adresse': ('adresse', _str_val('adresse')),
            'numero_etudiant': ('numero_etudiant', _str_val('numero_etudiant')),
            'formation': ('formation', _str_val('formation')),
            'niveau_etude': ('niveau_etude', _str_val('niveau_etude')),
            'date_debut_formation': ('date_debut_formation', _date_val('date_debut_formation')),
        },
        conflict_message='A student with this email or student number already exists.',
    )


@_api_view('GET', 'POST')
def contacts_urgence_view(request):
    if request.method == 'GET':
        qs = ContactUrgence.objects.order_by('id_contact')
        if request.GET.get('etudiant'):
            qs = qs.filter(etudiant_id=parse_positive_int(request.GET['etudiant'], 'etudiant'))
        return JsonResponse({'contacts_urgence': [_serialize_contact(c) for c in qs]})
    payload = parse_json_body(request)
    etudiant = _resolve_fk(Etudiant, payload.get('id_etudiant'), 'id_etudiant')
    contact = creer_contact_urgence(
        etudiant=etudiant,
        nom=payload.get('nom', ''),
        prenom=payload.get('prenom', ''),
        telephone=payload.get('telephone', ''),
        relation=payload.get('relation', ''),
    )
    return JsonResponse(_serialize_contact(contact), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def contact_urgence_detail_view(request, id_contact):
    return _handle_detail(
        request,
        ContactUrgence,
        id_contact,
        _serialize_contact,
        {
            'id_etudiant': ('etudiant', _fk_val(Etudiant, 'id_etudiant')),
            'nom': ('nom', _str_val('nom')),
            'prenom': ('prenom', _str_val('prenom')),
            'telephone': ('telephone', _str_val('telephone')),
            'relation': ('relation', _str_val('relation')),
        },
    )


@_api_view('GET', 'POST')
def garants_view(request):
    if request.method == 'GET':
        return JsonResponse({'garants': [_serialize_garant(g) for g in Garant.objects.order_by('id_garant')]})
    payload = parse_json_body(request)
    garant = creer_garant(
        nom=payload.get('nom', ''),
        prenom=payload.get('prenom', ''),
        relation=payload.get('relation', ''),
        adresse=payload.get('adresse', ''),
        telephone=payload.get('telephone', ''),
        email=payload.get('email', ''),
        statut_verification=payload.get('statut_verification', 'en_attente'),
    )
    return JsonResponse(_serialize_garant(garant), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def garant_detail_view(request, id_garant):
    return _handle_detail(
        request,
        Garant,
        id_garant,
        _serialize_garant,
        {
            'nom': ('nom', _str_val('nom')),
            'prenom': ('prenom', _str_val('prenom')),
            'relation': ('relation', _str_val('relation')),
            'adresse': ('adresse', _str_val('adresse')),
            'telephone': ('telephone', _str_val('telephone')),
            'email': ('email', _str_val('email')),
            'statut_verification': ('statut_verification', _str_val('statut_verification')),
        },
    )


@_api_view('GET', 'POST')
def candidatures_view(request):
    if request.method == 'GET':
        qs = Candidature.objects.order_by('id_candidature')
        if request.GET.get('etudiant'):
            qs = qs.filter(etudiant_id=parse_positive_int(request.GET['etudiant'], 'etudiant'))
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'candidatures': [_serialize_candidature(c) for c in qs]})
    payload = parse_json_body(request)
    etudiant = _resolve_fk(Etudiant, payload.get('id_etudiant'), 'id_etudiant')
    garants = _resolve_fk_list(Garant, payload.get('garants'), 'garants')
    candidature = creer_candidature(
        etudiant=etudiant,
        date_arrivee=parse_iso_date(payload.get('date_arrivee'), 'date_arrivee'),
        duree_souhaitee=parse_positive_int(payload.get('duree_souhaitee'), 'duree_souhaitee'),
        budget=parse_decimal(payload.get('budget'), 'budget'),
        date_soumission=_optional_date(payload, 'date_soumission'),
        garants=garants,
        statut=payload.get('statut', 'soumise'),
        date_decision=_optional_date(payload, 'date_decision'),
        motif_refus=payload.get('motif_refus', ''),
    )
    return JsonResponse(_serialize_candidature(candidature), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def candidature_detail_view(request, id_candidature):
    return _handle_detail(
        request,
        Candidature,
        id_candidature,
        _serialize_candidature,
        {
            'id_etudiant': ('etudiant', _fk_val(Etudiant, 'id_etudiant')),
            'garants': ('garants', _fk_list_val(Garant, 'garants')),
            'date_soumission': ('date_soumission', _date_val('date_soumission')),
            'date_arrivee': ('date_arrivee', _date_val('date_arrivee')),
            'duree_souhaitee': ('duree_souhaitee', _pos_int_val('duree_souhaitee')),
            'budget': ('budget', _dec_val('budget')),
            'statut': ('statut', _str_val('statut')),
            'date_decision': ('date_decision', _date_val('date_decision', optional=True)),
            'motif_refus': ('motif_refus', _str_val('motif_refus')),
        },
    )


@_api_view('GET', 'POST')
def preferences_view(request):
    if request.method == 'GET':
        qs = Preference.objects.order_by('candidature_id', 'rang', 'id_preference')
        if request.GET.get('candidature'):
            qs = qs.filter(candidature_id=parse_positive_int(request.GET['candidature'], 'candidature'))
        return JsonResponse({'preferences': [_serialize_preference(p) for p in qs]})
    payload = parse_json_body(request)
    candidature = _resolve_fk(Candidature, payload.get('id_candidature'), 'id_candidature')
    type_logement = _resolve_fk(TypeLogement, payload.get('id_type'), 'id_type', required=False)
    preference = ajouter_preference(
        candidature=candidature,
        rang=parse_positive_int(payload.get('rang'), 'rang'),
        borough_souhaite=payload.get('borough_souhaite', ''),
        budget_max=parse_decimal(payload.get('budget_max'), 'budget_max'),
        type_logement=type_logement,
    )
    return JsonResponse(_serialize_preference(preference), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def preference_detail_view(request, id_preference):
    return _handle_detail(
        request,
        Preference,
        id_preference,
        _serialize_preference,
        {
            'id_candidature': ('candidature', _fk_val(Candidature, 'id_candidature')),
            'id_type': ('type_logement', _fk_val(TypeLogement, 'id_type', required=False)),
            'rang': ('rang', _pos_int_val('rang')),
            'borough_souhaite': ('borough_souhaite', _str_val('borough_souhaite')),
            'budget_max': ('budget_max', _dec_val('budget_max')),
        },
        conflict_message='A preference already exists for this rank on this application.',
    )


@_api_view('GET', 'POST')
def documents_view(request):
    if request.method == 'GET':
        qs = Document.objects.order_by('id_document')
        if request.GET.get('candidature'):
            qs = qs.filter(candidature_id=parse_positive_int(request.GET['candidature'], 'candidature'))
        if request.GET.get('statut_verification'):
            qs = qs.filter(statut_verification=request.GET['statut_verification'])
        return JsonResponse({'documents': [_serialize_document(d) for d in qs]})
    payload = parse_json_body(request)
    candidature = _resolve_fk(Candidature, payload.get('id_candidature'), 'id_candidature')
    document = creer_document(
        candidature=candidature,
        type_document=payload.get('type_document', ''),
        chemin_fichier=payload.get('chemin_fichier', ''),
        date_upload=_optional_datetime(payload, 'date_upload'),
        statut_verification=payload.get('statut_verification', 'en_attente'),
    )
    return JsonResponse(_serialize_document(document), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def document_detail_view(request, id_document):
    return _handle_detail(
        request,
        Document,
        id_document,
        _serialize_document,
        {
            'id_candidature': ('candidature', _fk_val(Candidature, 'id_candidature')),
            'type_document': ('type_document', _str_val('type_document')),
            'chemin_fichier': ('chemin_fichier', _str_val('chemin_fichier')),
            'date_upload': ('date_upload', _dt_val('date_upload')),
            'statut_verification': ('statut_verification', _str_val('statut_verification')),
        },
    )


@_api_view('GET', 'POST')
def offres_view(request):
    if request.method == 'GET':
        qs = Offre.objects.order_by('id_offre')
        if request.GET.get('candidature'):
            qs = qs.filter(candidature_id=parse_positive_int(request.GET['candidature'], 'candidature'))
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'offres': [_serialize_offre(o) for o in qs]})
    payload = parse_json_body(request)
    candidature = _resolve_fk(Candidature, payload.get('id_candidature'), 'id_candidature')
    unite = _resolve_fk(UniteLogement, payload.get('id_unite'), 'id_unite')
    offre = creer_offre(
        candidature=candidature,
        unite_logement=unite,
        date_expiration=parse_iso_date(payload.get('date_expiration'), 'date_expiration'),
        montant_estime=parse_decimal(payload.get('montant_estime'), 'montant_estime'),
        date_offre=_optional_date(payload, 'date_offre'),
    )
    return JsonResponse(_serialize_offre(offre), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def offre_detail_view(request, id_offre):
    return _handle_detail(
        request,
        Offre,
        id_offre,
        _serialize_offre,
        {
            'id_candidature': ('candidature', _fk_val(Candidature, 'id_candidature')),
            'id_unite': ('unite_logement', _fk_val(UniteLogement, 'id_unite')),
            'date_offre': ('date_offre', _date_val('date_offre')),
            'date_expiration': ('date_expiration', _date_val('date_expiration')),
            'montant_estime': ('montant_estime', _dec_val('montant_estime')),
            'statut': ('statut', _str_val('statut')),
        },
    )


@_api_view('POST')
def accepter_offre_view(request, id_offre):
    offre = _get_or_404(Offre, id_offre)
    payload = parse_json_body(request)
    reservation = accepter_offre_et_reserver(
        offre=offre,
        date_arrivee=parse_iso_date(payload.get('date_arrivee'), 'date_arrivee'),
        date_depart=parse_iso_date(payload.get('date_depart'), 'date_depart'),
        date_reservation=_optional_date(payload, 'date_reservation'),
    )
    return JsonResponse(_serialize_reservation(reservation), status=201)


@_api_view('GET', 'POST')
def reservations_view(request):
    if request.method == 'GET':
        qs = Reservation.objects.order_by('id_reservation')
        if request.GET.get('unite'):
            qs = qs.filter(unite_logement_id=parse_positive_int(request.GET['unite'], 'unite'))
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'reservations': [_serialize_reservation(r) for r in qs]})
    payload = parse_json_body(request)
    unite = _resolve_fk(UniteLogement, payload.get('id_unite'), 'id_unite')
    offre = _resolve_fk(Offre, payload.get('id_offre'), 'id_offre', required=False)
    reservation = creer_reservation(
        unite_logement=unite,
        date_arrivee=parse_iso_date(payload.get('date_arrivee'), 'date_arrivee'),
        date_depart=parse_iso_date(payload.get('date_depart'), 'date_depart'),
        offre=offre,
        date_reservation=_optional_date(payload, 'date_reservation'),
        statut=payload.get('statut', 'en_attente'),
    )
    return JsonResponse(_serialize_reservation(reservation), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def reservation_detail_view(request, id_reservation):
    return _handle_detail(
        request,
        Reservation,
        id_reservation,
        _serialize_reservation,
        {
            'id_offre': ('offre', _fk_val(Offre, 'id_offre', required=False)),
            'id_unite': ('unite_logement', _fk_val(UniteLogement, 'id_unite')),
            'date_reservation': ('date_reservation', _date_val('date_reservation')),
            'date_arrivee': ('date_arrivee', _date_val('date_arrivee')),
            'date_depart': ('date_depart', _date_val('date_depart')),
            'statut': ('statut', _str_val('statut')),
        },
        conflict_message='Une réservation existe déjà pour cette offre.',
    )


@_api_view('POST')
def creer_contrat_view(request, id_reservation):
    reservation = _get_or_404(Reservation, id_reservation)
    payload = parse_json_body(request)
    contrat = creer_contrat_depuis_reservation(
        reservation=reservation,
        loyer=parse_decimal(payload.get('loyer'), 'loyer'),
        periodicite=payload.get('periodicite', 'mensuel'),
        date_creation=_optional_date(payload, 'date_creation'),
    )
    return JsonResponse(_serialize_contrat(contrat), status=201)


@_api_view('GET', 'POST')
def contrats_view(request):
    if request.method == 'GET':
        qs = Contrat.objects.order_by('id_contrat')
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'contrats': [_serialize_contrat(c) for c in qs]})
    payload = parse_json_body(request)
    reservation = _resolve_fk(Reservation, payload.get('id_reservation'), 'id_reservation', required=False)
    occupants = _resolve_fk_list(Etudiant, payload.get('occupants'), 'occupants')
    contrat = creer_contrat(
        loyer=parse_decimal(payload.get('loyer'), 'loyer'),
        periodicite=payload.get('periodicite', 'mensuel'),
        reservation=reservation,
        date_creation=_optional_date(payload, 'date_creation'),
        date_envoi=_optional_date(payload, 'date_envoi'),
        date_acceptation=_optional_date(payload, 'date_acceptation'),
        version=parse_positive_int(payload.get('version', 1), 'version'),
        statut=payload.get('statut', 'brouillon'),
        occupants=occupants,
    )
    return JsonResponse(_serialize_contrat(contrat), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def contrat_detail_view(request, id_contrat):
    return _handle_detail(
        request,
        Contrat,
        id_contrat,
        _serialize_contrat,
        {
            'id_reservation': ('reservation', _fk_val(Reservation, 'id_reservation', required=False)),
            'date_creation': ('date_creation', _date_val('date_creation')),
            'date_envoi': ('date_envoi', _date_val('date_envoi', optional=True)),
            'date_acceptation': ('date_acceptation', _date_val('date_acceptation', optional=True)),
            'version': ('version', _pos_int_val('version')),
            'statut': ('statut', _str_val('statut')),
            'loyer': ('loyer', _dec_val('loyer')),
            'periodicite': ('periodicite', _str_val('periodicite')),
        },
        conflict_message='Un contrat existe déjà pour cette réservation.',
    )


@_api_view('GET', 'POST')
def ajouter_occupant_view(request, id_contrat):
    contrat = _get_or_404(Contrat, id_contrat)
    if request.method == 'GET':
        return JsonResponse({
            'id_contrat': contrat.id_contrat,
            'occupants': [_serialize_etudiant(e) for e in contrat.occupants.order_by('id_etudiant')],
        })
    payload = parse_json_body(request)
    etudiant = _resolve_fk(Etudiant, payload.get('id_etudiant'), 'id_etudiant')
    ajouter_occupant_contrat(contrat, etudiant)
    return JsonResponse({
        'id_contrat': contrat.id_contrat,
        'nombre_occupants': contrat.occupants.count(),
    })


@_api_view('GET', 'POST')
def generer_echeances_view(request, id_contrat):
    contrat = _get_or_404(Contrat, id_contrat)
    if request.method == 'GET':
        return JsonResponse({
            'echeances': [_serialize_echeance(e) for e in contrat.echeances.order_by('date_limite')]
        })
    payload = parse_json_body(request)
    montant_du = parse_decimal(payload['montant_du'], 'montant_du') if payload.get('montant_du') is not None else None
    echeances = generer_echeances(
        contrat=contrat,
        nombre_echeances=parse_positive_int(payload.get('nombre_echeances'), 'nombre_echeances'),
        premiere_date_limite=parse_iso_date(payload.get('premiere_date_limite'), 'premiere_date_limite'),
        montant_du=montant_du,
    )
    return JsonResponse({'echeances': [_serialize_echeance(e) for e in echeances]}, status=201)


@_api_view('GET', 'POST')
def echeances_view(request):
    if request.method == 'GET':
        qs = Echeance.objects.order_by('id_echeance')
        if request.GET.get('contrat'):
            qs = qs.filter(contrat_id=parse_positive_int(request.GET['contrat'], 'contrat'))
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'echeances': [_serialize_echeance(e) for e in qs]})
    payload = parse_json_body(request)
    contrat = _resolve_fk(Contrat, payload.get('id_contrat'), 'id_contrat')
    echeance = creer_echeance(
        contrat=contrat,
        montant_du=parse_decimal(payload.get('montant_du'), 'montant_du'),
        date_limite=parse_iso_date(payload.get('date_limite'), 'date_limite'),
        periode_couverte=payload.get('periode_couverte', ''),
        statut=payload.get('statut', 'a_payer'),
    )
    return JsonResponse(_serialize_echeance(echeance), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def echeance_detail_view(request, id_echeance):
    return _handle_detail(
        request,
        Echeance,
        id_echeance,
        _serialize_echeance,
        {
            'id_contrat': ('contrat', _fk_val(Contrat, 'id_contrat')),
            'montant_du': ('montant_du', _dec_val('montant_du')),
            'date_limite': ('date_limite', _date_val('date_limite')),
            'periode_couverte': ('periode_couverte', _str_val('periode_couverte')),
            'statut': ('statut', _str_val('statut')),
        },
    )


@_api_view('POST')
def facturer_echeance_view(request, id_echeance):
    echeance = _get_or_404(Echeance, id_echeance)
    payload = parse_json_body(request)
    facture = facturer_echeance(echeance=echeance, date_emission=_optional_date(payload, 'date_emission'))
    return JsonResponse(_serialize_facture(facture), status=201)


@_api_view('GET', 'POST')
def factures_view(request):
    if request.method == 'GET':
        qs = Facture.objects.order_by('id_facture')
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'factures': [_serialize_facture(f) for f in qs]})
    payload = parse_json_body(request)
    echeance = _resolve_fk(Echeance, payload.get('id_echeance'), 'id_echeance', required=False)
    montant_total = parse_decimal(payload.get('montant_total'), 'montant_total') if echeance is None else None
    facture = creer_facture(
        montant_total=montant_total,
        echeance=echeance,
        date_emission=_optional_date(payload, 'date_emission'),
        statut=payload.get('statut', 'emise'),
    )
    return JsonResponse(_serialize_facture(facture), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def facture_detail_view(request, id_facture):
    return _handle_detail(
        request,
        Facture,
        id_facture,
        _serialize_facture,
        {
            'date_emission': ('date_emission', _date_val('date_emission')),
            'montant_total': ('montant_total', _dec_val('montant_total')),
            'statut': ('statut', _str_val('statut')),
        },
    )


@_api_view('GET', 'POST')
def paiements_view(request):
    if request.method == 'GET':
        qs = Paiement.objects.order_by('id_paiement')
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'paiements': [_serialize_paiement(p) for p in qs]})
    payload = parse_json_body(request)
    paiement = creer_paiement(
        montant=parse_decimal(payload.get('montant'), 'montant'),
        methode=payload.get('methode', ''),
        reference=payload.get('reference', ''),
        date_paiement=_optional_date(payload, 'date_paiement'),
        statut=payload.get('statut', 'recu'),
    )
    return JsonResponse(_serialize_paiement(paiement), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def paiement_detail_view(request, id_paiement):
    return _handle_detail(
        request,
        Paiement,
        id_paiement,
        _serialize_paiement,
        {
            'date_paiement': ('date_paiement', _date_val('date_paiement')),
            'montant': ('montant', _dec_val('montant')),
            'methode': ('methode', _str_val('methode')),
            'reference': ('reference', _str_val('reference')),
            'statut': ('statut', _str_val('statut')),
        },
        conflict_message='A payment with this reference already exists.',
    )


@_api_view('POST')
def affecter_paiement_view(request):
    payload = parse_json_body(request)
    paiement = _resolve_fk(Paiement, payload.get('id_paiement'), 'id_paiement')
    facture = _resolve_fk(Facture, payload.get('id_facture'), 'id_facture')
    reglement = affecter_paiement_facture(
        paiement=paiement,
        facture=facture,
        montant_affecte=parse_decimal(payload.get('montant_affecte'), 'montant_affecte'),
    )
    return JsonResponse(
        {
            'id_paiement': reglement.paiement_id,
            'id_facture': reglement.facture_id,
            'montant_affecte': serialize_decimal(reglement.montant_affecte),
            'statut_facture': facture.statut,
        },
        status=201,
    )


@_api_view('GET')
def reglements_factures_view(request):
    qs = ReglementFacture.objects.order_by('id')
    if request.GET.get('paiement'):
        qs = qs.filter(paiement_id=parse_positive_int(request.GET['paiement'], 'paiement'))
    if request.GET.get('facture'):
        qs = qs.filter(facture_id=parse_positive_int(request.GET['facture'], 'facture'))
    return JsonResponse({'reglements_factures': [_serialize_reglement(r) for r in qs]})


@_api_view('GET', 'POST')
def enregistrer_caution_view(request, id_contrat):
    contrat = _get_or_404(Contrat, id_contrat)
    if request.method == 'GET':
        caution = Caution.objects.filter(contrat=contrat).first()
        if caution is None:
            raise _NotFoundError('Aucune caution trouvée pour ce contrat.')
        return JsonResponse(_serialize_caution(caution))
    payload = parse_json_body(request)
    caution = enregistrer_caution(
        contrat=contrat,
        montant_initial=parse_decimal(payload.get('montant_initial'), 'montant_initial'),
        date_reception=_optional_date(payload, 'date_reception'),
    )
    return JsonResponse(_serialize_caution(caution), status=201)


@_api_view('GET', 'POST')
def cautions_view(request):
    if request.method == 'GET':
        qs = Caution.objects.order_by('id_caution')
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'cautions': [_serialize_caution(c) for c in qs]})
    payload = parse_json_body(request)
    contrat = _resolve_fk(Contrat, payload.get('id_contrat'), 'id_contrat', required=False)
    caution = creer_caution(
        montant_initial=parse_decimal(payload.get('montant_initial'), 'montant_initial'),
        contrat=contrat,
        date_reception=_optional_date(payload, 'date_reception'),
    )
    return JsonResponse(_serialize_caution(caution), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def caution_detail_view(request, id_caution):
    return _handle_detail(
        request,
        Caution,
        id_caution,
        _serialize_caution,
        {
            'montant_initial': ('montant_initial', _dec_val('montant_initial')),
            'date_reception': ('date_reception', _date_val('date_reception')),
            'statut': ('statut', _str_val('statut')),
        },
    )


@_api_view('GET', 'POST')
def deduction_caution_view(request, id_caution):
    caution = _get_or_404(Caution, id_caution)
    if request.method == 'GET':
        return JsonResponse({'deductions': [_serialize_deduction(d) for d in caution.deductions.order_by('id_deduction')]})
    payload = parse_json_body(request)
    deduction = ajouter_deduction(
        caution=caution,
        montant=parse_decimal(payload.get('montant'), 'montant'),
        motif=payload.get('motif', ''),
        date_deduction=_optional_date(payload, 'date_deduction'),
    )
    return JsonResponse(
        {
            'id_deduction': deduction.id_deduction,
            'solde': serialize_decimal(calculer_solde_caution(caution)),
            'statut_caution': caution.statut,
        },
        status=201,
    )


@_api_view('GET')
def deductions_view(request):
    qs = Deduction.objects.order_by('id_deduction')
    if request.GET.get('caution'):
        qs = qs.filter(caution_id=parse_positive_int(request.GET['caution'], 'caution'))
    return JsonResponse({'deductions': [_serialize_deduction(d) for d in qs]})


@_api_view('GET', 'PATCH', 'DELETE')
def deduction_detail_view(request, id_deduction):
    return _handle_detail(
        request,
        Deduction,
        id_deduction,
        _serialize_deduction,
        {
            'montant': ('montant', _dec_val('montant')),
            'motif': ('motif', _str_val('motif')),
            'date_deduction': ('date_deduction', _date_val('date_deduction')),
        },
    )


@_api_view('GET', 'POST')
def remboursement_caution_view(request, id_caution):
    caution = _get_or_404(Caution, id_caution)
    if request.method == 'GET':
        return JsonResponse({
            'remboursements': [_serialize_remboursement(r) for r in caution.remboursements.order_by('id_remboursement')]
        })
    payload = parse_json_body(request)
    remboursement = enregistrer_remboursement(
        caution=caution,
        montant=parse_decimal(payload.get('montant'), 'montant'),
        reference=payload.get('reference', ''),
        date_remboursement=_optional_date(payload, 'date_remboursement'),
    )
    return JsonResponse(
        {
            'id_remboursement': remboursement.id_remboursement,
            'solde': serialize_decimal(calculer_solde_caution(caution)),
            'statut_caution': caution.statut,
        },
        status=201,
    )


@_api_view('GET')
def remboursements_view(request):
    qs = Remboursement.objects.order_by('id_remboursement')
    if request.GET.get('caution'):
        qs = qs.filter(caution_id=parse_positive_int(request.GET['caution'], 'caution'))
    return JsonResponse({'remboursements': [_serialize_remboursement(r) for r in qs]})


@_api_view('GET', 'PATCH', 'DELETE')
def remboursement_detail_view(request, id_remboursement):
    return _handle_detail(
        request,
        Remboursement,
        id_remboursement,
        _serialize_remboursement,
        {
            'montant': ('montant', _dec_val('montant')),
            'date_remboursement': ('date_remboursement', _date_val('date_remboursement')),
            'reference': ('reference', _str_val('reference')),
        },
        conflict_message='A refund with this reference already exists.',
    )


@_api_view('GET', 'POST')
def inspections_view(request, id_contrat):
    contrat = _get_or_404(Contrat, id_contrat)
    if request.method == 'GET':
        return JsonResponse({'inspections': [_serialize_inspection(i) for i in contrat.inspections.order_by('id_inspection')]})
    payload = parse_json_body(request)
    inspection = creer_inspection(
        contrat=contrat,
        type_inspection=payload.get('type_inspection', ''),
        date_inspection=_optional_date(payload, 'date_inspection'),
        observations=payload.get('observations', ''),
        elements=payload.get('elements'),
    )
    return JsonResponse(_serialize_inspection(inspection), status=201)


@_api_view('GET', 'POST')
def inspections_list_view(request):
    if request.method == 'GET':
        qs = Inspection.objects.order_by('id_inspection')
        if request.GET.get('contrat'):
            qs = qs.filter(contrat_id=parse_positive_int(request.GET['contrat'], 'contrat'))
        return JsonResponse({'inspections': [_serialize_inspection(i) for i in qs]})
    payload = parse_json_body(request)
    contrat = _resolve_fk(Contrat, payload.get('id_contrat'), 'id_contrat')
    inspection = creer_inspection(
        contrat=contrat,
        type_inspection=payload.get('type_inspection', ''),
        date_inspection=_optional_date(payload, 'date_inspection'),
        observations=payload.get('observations', ''),
        elements=payload.get('elements'),
    )
    return JsonResponse(_serialize_inspection(inspection), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def inspection_detail_view(request, id_inspection):
    return _handle_detail(
        request,
        Inspection,
        id_inspection,
        _serialize_inspection,
        {
            'id_contrat': ('contrat', _fk_val(Contrat, 'id_contrat')),
            'date_inspection': ('date_inspection', _date_val('date_inspection')),
            'type_inspection': ('type_inspection', _str_val('type_inspection')),
            'observations': ('observations', _str_val('observations')),
        },
    )


@_api_view('GET', 'POST')
def elements_inventaire_view(request):
    if request.method == 'GET':
        qs = ElementInventaire.objects.order_by('id_element')
        if request.GET.get('inspection'):
            qs = qs.filter(inspection_id=parse_positive_int(request.GET['inspection'], 'inspection'))
        return JsonResponse({'elements_inventaire': [_serialize_element(e) for e in qs]})
    payload = parse_json_body(request)
    inspection = _resolve_fk(Inspection, payload.get('id_inspection'), 'id_inspection')
    element = creer_element_inventaire(
        inspection=inspection,
        nom=payload.get('nom', ''),
        etat=payload.get('etat', ''),
        commentaire=payload.get('commentaire', ''),
    )
    return JsonResponse(_serialize_element(element), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def element_inventaire_detail_view(request, id_element):
    return _handle_detail(
        request,
        ElementInventaire,
        id_element,
        _serialize_element,
        {
            'id_inspection': ('inspection', _fk_val(Inspection, 'id_inspection')),
            'nom': ('nom', _str_val('nom')),
            'etat': ('etat', _str_val('etat')),
            'commentaire': ('commentaire', _str_val('commentaire')),
        },
    )


@_api_view('GET', 'POST')
def verifications_location_view(request):
    if request.method == 'GET':
        qs = VerificationLocation.objects.order_by('id_verification')
        if request.GET.get('etudiant'):
            qs = qs.filter(etudiant_id=parse_positive_int(request.GET['etudiant'], 'etudiant'))
        return JsonResponse({'verifications_location': [_serialize_verification(v) for v in qs]})
    payload = parse_json_body(request)
    etudiant = _resolve_fk(Etudiant, payload.get('id_etudiant'), 'id_etudiant')
    verification = creer_verification_location(
        etudiant=etudiant,
        methode=payload.get('methode', ''),
        resultat=payload.get('resultat', ''),
        date_verification=_optional_date(payload, 'date_verification'),
    )
    return JsonResponse(_serialize_verification(verification), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def verification_location_detail_view(request, id_verification):
    return _handle_detail(
        request,
        VerificationLocation,
        id_verification,
        _serialize_verification,
        {
            'id_etudiant': ('etudiant', _fk_val(Etudiant, 'id_etudiant')),
            'date_verification': ('date_verification', _date_val('date_verification')),
            'methode': ('methode', _str_val('methode')),
            'resultat': ('resultat', _str_val('resultat')),
        },
    )


@_api_view('GET', 'POST')
def categories_incident_view(request):
    if request.method == 'GET':
        return JsonResponse({
            'categories_incident': [_serialize_categorie(c) for c in CategorieIncident.objects.order_by('id_categorie')]
        })
    payload = parse_json_body(request)
    categorie = creer_categorie_incident(payload.get('libelle', ''), payload.get('description', ''))
    return JsonResponse(_serialize_categorie(categorie), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def categorie_incident_detail_view(request, id_categorie):
    return _handle_detail(
        request,
        CategorieIncident,
        id_categorie,
        _serialize_categorie,
        {
            'libelle': ('libelle', _str_val('libelle')),
            'description': ('description', _str_val('description')),
        },
        conflict_message="An incident category with this label already exists.",
    )


@_api_view('GET', 'POST')
def demandes_maintenance_view(request):
    if request.method == 'GET':
        qs = DemandeMaintenance.objects.order_by('id_demande')
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        if request.GET.get('urgence'):
            qs = qs.filter(urgence=request.GET['urgence'])
        if request.GET.get('etudiant'):
            qs = qs.filter(etudiant_id=parse_positive_int(request.GET['etudiant'], 'etudiant'))
        return JsonResponse({'demandes_maintenance': [_serialize_demande(d) for d in qs]})
    payload = parse_json_body(request)
    etudiant = _resolve_fk(Etudiant, payload.get('id_etudiant'), 'id_etudiant')
    categorie = _resolve_fk(CategorieIncident, payload.get('id_categorie'), 'id_categorie')
    unite = _resolve_fk(UniteLogement, payload.get('id_unite'), 'id_unite', required=False)
    demande = creer_demande_maintenance(
        etudiant=etudiant,
        categorie=categorie,
        description=payload.get('description', ''),
        unite_logement=unite,
        urgence=payload.get('urgence', 'normale'),
        date_creation=_optional_datetime(payload, 'date_creation'),
    )
    return JsonResponse(_serialize_demande(demande), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def demande_maintenance_detail_view(request, id_demande):
    return _handle_detail(
        request,
        DemandeMaintenance,
        id_demande,
        _serialize_demande,
        {
            'id_etudiant': ('etudiant', _fk_val(Etudiant, 'id_etudiant')),
            'id_categorie': ('categorie', _fk_val(CategorieIncident, 'id_categorie')),
            'id_unite': ('unite_logement', _fk_val(UniteLogement, 'id_unite', required=False)),
            'date_creation': ('date_creation', _dt_val('date_creation')),
            'description': ('description', _str_val('description')),
            'urgence': ('urgence', _str_val('urgence')),
            'statut': ('statut', _str_val('statut')),
            'date_resolution': ('date_resolution', _dt_val('date_resolution', optional=True)),
        },
    )


@_api_view('GET', 'POST')
def techniciens_view(request):
    if request.method == 'GET':
        return JsonResponse({'techniciens': [_serialize_technicien(t) for t in Technicien.objects.order_by('id_technicien')]})
    payload = parse_json_body(request)
    technicien = creer_technicien(
        nom=payload.get('nom', ''),
        prenom=payload.get('prenom', ''),
        telephone=payload.get('telephone', ''),
        email=payload.get('email', ''),
    )
    return JsonResponse(_serialize_technicien(technicien), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def technicien_detail_view(request, id_technicien):
    return _handle_detail(
        request,
        Technicien,
        id_technicien,
        _serialize_technicien,
        {
            'nom': ('nom', _str_val('nom')),
            'prenom': ('prenom', _str_val('prenom')),
            'telephone': ('telephone', _str_val('telephone')),
            'email': ('email', _str_val('email')),
        },
        conflict_message='A technician with this email already exists.',
    )


@_api_view('GET', 'POST')
def interventions_view(request, id_demande):
    demande = _get_or_404(DemandeMaintenance, id_demande)
    if request.method == 'GET':
        return JsonResponse({
            'interventions': [_serialize_intervention(i) for i in demande.interventions.order_by('id_intervention')]
        })
    payload = parse_json_body(request)
    technicien = _resolve_fk(Technicien, payload.get('id_technicien'), 'id_technicien', required=False)
    intervention = creer_intervention(
        demande=demande,
        technicien=technicien,
        date_intervention=_optional_datetime(payload, 'date_intervention'),
        diagnostic=payload.get('diagnostic', ''),
        travail_effectue=payload.get('travail_effectue', ''),
        duree=parse_non_negative_int(payload.get('duree', 0), 'duree'),
        observations=payload.get('observations', ''),
        resoudre=parse_bool(payload.get('resoudre'), False),
    )
    return JsonResponse(
        {
            'id_intervention': intervention.id_intervention,
            'statut_demande': demande.statut,
        },
        status=201,
    )


@_api_view('GET', 'POST')
def interventions_list_view(request):
    if request.method == 'GET':
        qs = Intervention.objects.order_by('id_intervention')
        if request.GET.get('demande'):
            qs = qs.filter(demande_id=parse_positive_int(request.GET['demande'], 'demande'))
        if request.GET.get('technicien'):
            qs = qs.filter(technicien_id=parse_positive_int(request.GET['technicien'], 'technicien'))
        return JsonResponse({'interventions': [_serialize_intervention(i) for i in qs]})
    payload = parse_json_body(request)
    demande = _resolve_fk(DemandeMaintenance, payload.get('id_demande'), 'id_demande')
    technicien = _resolve_fk(Technicien, payload.get('id_technicien'), 'id_technicien', required=False)
    intervention = creer_intervention(
        demande=demande,
        technicien=technicien,
        date_intervention=_optional_datetime(payload, 'date_intervention'),
        diagnostic=payload.get('diagnostic', ''),
        travail_effectue=payload.get('travail_effectue', ''),
        duree=parse_non_negative_int(payload.get('duree', 0), 'duree'),
        observations=payload.get('observations', ''),
        resoudre=parse_bool(payload.get('resoudre'), False),
    )
    return JsonResponse(_serialize_intervention(intervention), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def intervention_detail_view(request, id_intervention):
    return _handle_detail(
        request,
        Intervention,
        id_intervention,
        _serialize_intervention,
        {
            'id_demande': ('demande', _fk_val(DemandeMaintenance, 'id_demande')),
            'id_technicien': ('technicien', _fk_val(Technicien, 'id_technicien', required=False)),
            'date_intervention': ('date_intervention', _dt_val('date_intervention')),
            'diagnostic': ('diagnostic', _str_val('diagnostic')),
            'travail_effectue': ('travail_effectue', _str_val('travail_effectue')),
            'duree': ('duree', _non_neg_int_val('duree')),
            'observations': ('observations', _str_val('observations')),
        },
    )


@_api_view('GET', 'POST')
def reclamations_view(request):
    if request.method == 'GET':
        qs = Reclamation.objects.order_by('id_reclamation')
        if request.GET.get('etudiant'):
            qs = qs.filter(etudiant_id=parse_positive_int(request.GET['etudiant'], 'etudiant'))
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'reclamations': [_serialize_reclamation(r) for r in qs]})
    payload = parse_json_body(request)
    etudiant = _resolve_fk(Etudiant, payload.get('id_etudiant'), 'id_etudiant')
    reclamation = creer_reclamation(
        etudiant=etudiant,
        objet=payload.get('objet', ''),
        description=payload.get('description', ''),
        date_creation=_optional_datetime(payload, 'date_creation'),
        statut=payload.get('statut', 'ouverte'),
        reponse=payload.get('reponse', ''),
    )
    return JsonResponse(_serialize_reclamation(reclamation), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def reclamation_detail_view(request, id_reclamation):
    return _handle_detail(
        request,
        Reclamation,
        id_reclamation,
        _serialize_reclamation,
        {
            'id_etudiant': ('etudiant', _fk_val(Etudiant, 'id_etudiant')),
            'date_creation': ('date_creation', _dt_val('date_creation')),
            'objet': ('objet', _str_val('objet')),
            'description': ('description', _str_val('description')),
            'statut': ('statut', _str_val('statut')),
            'reponse': ('reponse', _str_val('reponse')),
        },
    )


@_api_view('GET', 'POST')
def roles_view(request):
    if request.method == 'GET':
        return JsonResponse({'roles': [_serialize_role(r) for r in Role.objects.order_by('id_role')]})
    payload = parse_json_body(request)
    role = creer_role(payload.get('nom_role', ''), payload.get('description', ''))
    return JsonResponse(_serialize_role(role), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def role_detail_view(request, id_role):
    return _handle_detail(
        request,
        Role,
        id_role,
        _serialize_role,
        {
            'nom_role': ('nom_role', _str_val('nom_role')),
            'description': ('description', _str_val('description')),
        },
        conflict_message='A role with this name already exists.',
    )


@_api_view('GET', 'POST')
def utilisateurs_view(request):
    if request.method == 'GET':
        qs = Utilisateur.objects.select_related('role').order_by('id_utilisateur')
        if request.GET.get('role'):
            qs = qs.filter(role_id=parse_positive_int(request.GET['role'], 'role'))
        if request.GET.get('statut'):
            qs = qs.filter(statut=request.GET['statut'])
        return JsonResponse({'utilisateurs': [_serialize_utilisateur(u) for u in qs]})
    payload = parse_json_body(request)
    role = _resolve_fk(Role, payload.get('id_role'), 'id_role')
    utilisateur = creer_utilisateur(
        role=role,
        email=payload.get('email', ''),
        mot_de_passe=payload.get('mot_de_passe', ''),
        date_creation=_optional_datetime(payload, 'date_creation'),
        statut=payload.get('statut', 'actif'),
    )
    return JsonResponse(_serialize_utilisateur(utilisateur), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def utilisateur_detail_view(request, id_utilisateur):
    qs = Utilisateur.objects.select_related('role')
    return _handle_detail(
        request,
        Utilisateur,
        id_utilisateur,
        _serialize_utilisateur,
        {
            'id_role': ('role', _fk_val(Role, 'id_role')),
            'email': ('email', _str_val('email')),
            'mot_de_passe': ('mot_de_passe', _str_val('mot_de_passe')),
            'date_creation': ('date_creation', _dt_val('date_creation')),
            'statut': ('statut', _str_val('statut')),
        },
        queryset=qs,
        conflict_message='A user with this email already exists.',
    )


@_api_view('GET', 'POST')
def personnel_view(request):
    if request.method == 'GET':
        return JsonResponse({'personnel': [_serialize_personnel(p) for p in Personnel.objects.order_by('id_personnel')]})
    payload = parse_json_body(request)
    utilisateur = _resolve_fk(Utilisateur, payload.get('id_utilisateur'), 'id_utilisateur', required=False)
    technicien = _resolve_fk(Technicien, payload.get('id_technicien'), 'id_technicien', required=False)
    membre = creer_personnel(
        nom=payload.get('nom', ''),
        prenom=payload.get('prenom', ''),
        telephone=payload.get('telephone', ''),
        email=payload.get('email', ''),
        fonction=payload.get('fonction', ''),
        utilisateur=utilisateur,
        technicien=technicien,
    )
    return JsonResponse(_serialize_personnel(membre), status=201)


@_api_view('GET', 'PATCH', 'DELETE')
def personnel_detail_view(request, id_personnel):
    return _handle_detail(
        request,
        Personnel,
        id_personnel,
        _serialize_personnel,
        {
            'id_utilisateur': ('utilisateur', _fk_val(Utilisateur, 'id_utilisateur', required=False)),
            'id_technicien': ('technicien', _fk_val(Technicien, 'id_technicien', required=False)),
            'nom': ('nom', _str_val('nom')),
            'prenom': ('prenom', _str_val('prenom')),
            'telephone': ('telephone', _str_val('telephone')),
            'email': ('email', _str_val('email')),
            'fonction': ('fonction', _str_val('fonction')),
        },
        conflict_message='A staff member with this email, user account, or technician already exists.',
    )


_BADGE_MAP = {
    'active': 'badge-success',
    'actif': 'badge-success',
    'disponible': 'badge-success',
    'acceptee': 'badge-success',
    'accepte': 'badge-success',
    'confirmee': 'badge-success',
    'valide': 'badge-success',
    'verifie': 'badge-success',
    'payee': 'badge-success',
    'recu': 'badge-success',
    'resolue': 'badge-success',
    'soldee': 'badge-success',
    'en_attente': 'badge-warning',
    'en_etude': 'badge-warning',
    'en_cours': 'badge-warning',
    'partiellement_payee': 'badge-warning',
    'partiellement_remboursee': 'badge-warning',
    'travaux': 'badge-warning',
    'maintenance': 'badge-warning',
    'haute': 'badge-warning',
    'soumise': 'badge-info',
    'emise': 'badge-info',
    'envoye': 'badge-info',
    'reservee': 'badge-info',
    'occupee': 'badge-info',
    'detenue': 'badge-info',
    'ouverte': 'badge-info',
    'facturee': 'badge-info',
    'a_payer': 'badge-warning',
    'normale': 'badge-info',
    'basse': 'badge-neutral',
    'inactive': 'badge-neutral',
    'inactif': 'badge-neutral',
    'brouillon': 'badge-neutral',
    'termine': 'badge-neutral',
    'terminee': 'badge-neutral',
    'fermee': 'badge-neutral',
    'expiree': 'badge-neutral',
    'refusee': 'badge-danger',
    'refuse': 'badge-danger',
    'rejete': 'badge-danger',
    'rejetee': 'badge-danger',
    'annulee': 'badge-danger',
    'resilie': 'badge-danger',
    'indisponible': 'badge-danger',
    'en_retard': 'badge-danger',
    'critique': 'badge-danger',
    'suspendu': 'badge-danger',
    'rembourse': 'badge-neutral',
}


def _badge_class(value):
    return _BADGE_MAP.get(str(value or '').lower(), 'badge-neutral')


def _extract_validation_errors(exc):
    field_errors = {}
    general_errors = []
    if hasattr(exc, 'message_dict') and exc.message_dict:
        for key, msgs in exc.message_dict.items():
            joined = ' '.join(str(m) for m in msgs)
            if key == '__all__':
                general_errors.append(joined)
            else:
                field_errors[key] = joined
                general_errors.append(f'{key} : {joined}')
    elif hasattr(exc, 'messages'):
        general_errors.extend(str(m) for m in exc.messages)
    else:
        general_errors.append(str(exc))
    return field_errors, general_errors


def _format_field_initial(spec, instance):
    attr = spec.get('attr', spec['name'])
    field_type = spec.get('type', 'text')
    if instance is None:
        if field_type == 'checkbox':
            return bool(spec.get('default', False))
        if field_type == 'multiselect':
            return [str(v) for v in spec.get('default', [])]
        default = spec.get('default', '')
        return '' if default is None else str(default)
    value = getattr(instance, attr, None)
    if field_type == 'checkbox':
        return bool(value)
    if field_type == 'multiselect':
        if value is None:
            return []
        return [str(pk) for pk in value.values_list('pk', flat=True)]
    if field_type == 'fk':
        fk_id = getattr(instance, f'{attr}_id', None)
        return '' if fk_id is None else str(fk_id)
    if field_type == 'date':
        return serialize_date(value) or ''
    if field_type == 'datetime-local':
        return value.strftime('%Y-%m-%dT%H:%M') if value is not None else ''
    if field_type == 'password':
        return ''
    if value is None:
        return ''
    return str(value)


def _build_form_fields(field_specs, post_data=None, instance=None, field_errors=None):
    field_errors = field_errors or {}
    rendered = []
    for spec in field_specs:
        name = spec['name']
        field_type = spec.get('type', 'text')
        options = [(str(k), str(v)) for k, v in spec.get('options', [])]
        item = {
            'name': name,
            'label': spec['label'],
            'type': 'select' if field_type == 'fk' else field_type,
            'required': spec.get('required', False),
            'placeholder': spec.get('placeholder', ''),
            'help_text': spec.get('help_text', ''),
            'full_width': spec.get('full_width', False),
            'rows': spec.get('rows', 3),
            'options': options,
            'error': field_errors.get(name) or field_errors.get(spec.get('attr', name), ''),
            'value': '',
            'values': [],
        }
        if post_data is not None:
            if field_type == 'checkbox':
                item['value'] = post_data.get(name) in ('1', 'on', 'true', 'True')
            elif field_type == 'multiselect':
                item['values'] = [str(v) for v in post_data.getlist(name)]
            else:
                item['value'] = post_data.get(name, '')
        else:
            initial = _format_field_initial(spec, instance)
            if field_type == 'multiselect':
                item['values'] = initial
            else:
                item['value'] = initial
        rendered.append(item)
    return rendered


def _parse_html_form_payload(field_specs, post_data, is_edit=False):
    parsed = {}
    errors = {}
    for spec in field_specs:
        name = spec['name']
        attr = spec.get('attr', name)
        field_type = spec.get('type', 'text')
        required = spec.get('required', False)
        if is_edit and field_type == 'password':
            raw_pwd = post_data.get(name, '')
            if not raw_pwd.strip():
                continue
            parsed[attr] = raw_pwd
            continue
        if field_type == 'checkbox':
            parsed[attr] = post_data.get(name) in ('1', 'on', 'true', 'True')
            continue
        if field_type == 'multiselect':
            raw_list = post_data.getlist(name)
            model = spec['model']
            try:
                objs = []
                for raw_id in raw_list:
                    pk = parse_positive_int(raw_id, name)
                    obj = model.objects.filter(pk=pk).first()
                    if obj is None:
                        raise ValidationError({name: f'{model._meta.verbose_name} introuvable (id={pk}).'})
                    objs.append(obj)
                parsed[attr] = objs
            except ValidationError as exc:
                f_err, _ = _extract_validation_errors(exc)
                errors.update(f_err)
            continue
        raw = post_data.get(name, '')
        if isinstance(raw, str):
            raw_stripped = raw.strip()
        else:
            raw_stripped = ''
        if not raw_stripped:
            if required:
                errors[name] = 'This field is required.'
            elif field_type in ('date', 'datetime-local', 'decimal', 'number', 'fk'):
                parsed[attr] = None
            else:
                parsed[attr] = ''
            continue
        try:
            if field_type == 'fk':
                model = spec['model']
                pk = parse_positive_int(raw_stripped, name)
                obj = model.objects.filter(pk=pk).first()
                if obj is None:
                    raise ValidationError({name: f'{model._meta.verbose_name} introuvable (id={pk}).'})
                parsed[attr] = obj
            elif field_type == 'decimal':
                parsed[attr] = parse_decimal(raw_stripped, name)
            elif field_type == 'number':
                num_mode = spec.get('number_mode', 'int')
                if num_mode == 'positive':
                    parsed[attr] = parse_positive_int(raw_stripped, name)
                elif num_mode == 'non_negative':
                    parsed[attr] = parse_non_negative_int(raw_stripped, name)
                else:
                    parsed[attr] = parse_int(raw_stripped, name)
            elif field_type == 'date':
                parsed[attr] = parse_iso_date(raw_stripped, name)
            elif field_type == 'datetime-local':
                parsed[attr] = parse_iso_datetime(raw_stripped, name)
            else:
                parsed[attr] = raw
        except ValidationError as exc:
            f_err, _ = _extract_validation_errors(exc)
            errors.update(f_err)
    if errors:
        raise ValidationError(errors)
    return parsed


def _render_list(
    request,
    page_title,
    columns,
    rows,
    page_subtitle='',
    create_url='',
    create_label='Nouveau',
    search_query='',
    search_placeholder='',
    filters=None,
    empty_message='',
    header_actions=None,
    topbar_context='',
):
    return render(
        request,
        'accommodation/resource_list.html',
        {
            'page_title': page_title,
            'page_subtitle': page_subtitle,
            'topbar_context': topbar_context or page_title,
            'create_url': create_url,
            'create_label': create_label,
            'search_query': search_query,
            'search_placeholder': search_placeholder,
            'filters': filters or [],
            'columns': columns,
            'rows': rows,
            'total_count': len(rows),
            'empty_message': empty_message,
            'header_actions': header_actions or [],
        },
    )


def _render_detail(
    request,
    page_title,
    fields,
    page_subtitle='',
    status_label='',
    status_badge_class='badge-neutral',
    back_url='',
    back_label='Back',
    edit_url='',
    delete_url='',
    workflow_actions=None,
    related_sections=None,
    topbar_context='',
    template_name='accommodation/resource_detail.html',
    extra_context=None,
):
    context = {
        'page_title': page_title,
        'page_subtitle': page_subtitle,
        'topbar_context': topbar_context or page_title,
        'status_label': status_label,
        'status_badge_class': status_badge_class,
        'back_url': back_url,
        'back_label': back_label,
        'edit_url': edit_url,
        'delete_url': delete_url,
        'workflow_actions': workflow_actions or [],
        'fields': fields,
        'related_sections': related_sections or [],
    }
    if extra_context:
        context.update(extra_context)
    return render(request, template_name, context)


def _render_create(
    request,
    page_title,
    field_specs,
    create_fn,
    success_url_fn,
    cancel_url,
    success_message='Record created successfully.',
    page_subtitle='',
    form_section_title='Created',
    submit_label='Créer',
):
    field_errors = {}
    general_errors = []
    post_data = None
    if request.method == 'POST':
        post_data = request.POST
        try:
            data = _parse_html_form_payload(field_specs, request.POST, is_edit=False)
            instance = create_fn(data)
            messages.success(request, success_message)
            return redirect(success_url_fn(instance))
        except (ValidationError, ConflitMetierError) as exc:
            field_errors, general_errors = _extract_validation_errors(exc)
    return render(
        request,
        'accommodation/resource_form.html',
        {
            'page_title': page_title,
            'page_subtitle': page_subtitle,
            'topbar_context': page_title,
            'form_section_title': form_section_title,
            'fields': _build_form_fields(field_specs, post_data=post_data, field_errors=field_errors),
            'form_errors': general_errors,
            'cancel_url': cancel_url,
            'submit_label': submit_label,
        },
    )


def _render_edit(
    request,
    instance,
    page_title,
    field_specs,
    success_url,
    cancel_url,
    success_message='Changes saved successfully.',
    page_subtitle='',
    form_section_title='Modification',
    submit_label='Enregistrer',
    conflict_message='A conflicting record already exists.',
):
    field_errors = {}
    general_errors = []
    post_data = None
    if request.method == 'POST':
        post_data = request.POST
        try:
            data = _parse_html_form_payload(field_specs, request.POST, is_edit=True)
            modifier_instance(instance, data, conflict_message=conflict_message)
            messages.success(request, success_message)
            return redirect(success_url)
        except (ValidationError, ConflitMetierError) as exc:
            field_errors, general_errors = _extract_validation_errors(exc)
    return render(
        request,
        'accommodation/resource_form.html',
        {
            'page_title': page_title,
            'page_subtitle': page_subtitle,
            'topbar_context': page_title,
            'form_section_title': form_section_title,
            'fields': _build_form_fields(field_specs, post_data=post_data, instance=instance, field_errors=field_errors),
            'form_errors': general_errors,
            'cancel_url': cancel_url,
            'submit_label': submit_label,
        },
    )


def _render_delete(
    request,
    instance,
    page_title,
    object_label,
    cancel_url,
    success_url,
    object_details=None,
    success_message='Record deleted successfully.',
    warning_message='',
):
    is_protected = False
    if request.method == 'POST':
        try:
            supprimer_instance(instance)
            messages.success(request, success_message)
            return redirect(success_url)
        except ConflitMetierError as exc:
            is_protected = True
            _, err_list = _extract_validation_errors(exc)
            warning_message = ' '.join(err_list)
    return render(
        request,
        'accommodation/resource_confirm_delete.html',
        {
            'page_title': page_title,
            'object_label': object_label,
            'object_details': object_details or [],
            'cancel_url': cancel_url,
            'is_protected': is_protected,
            'warning_message': warning_message,
        },
    )


def dashboard_view(request):
    unites_total = UniteLogement.objects.count()
    unites_disponibles = UniteLogement.objects.filter(statut='disponible').count()
    candidatures_total = Candidature.objects.count()
    candidatures_en_attente = Candidature.objects.filter(statut__in=('soumise', 'en_etude')).count()
    reservations_confirmees = Reservation.objects.filter(statut='confirmee').count()
    contrats_actifs = Contrat.objects.filter(statut='actif').count()
    factures_impayees_qs = Facture.objects.filter(statut__in=('emise', 'partiellement_payee'))
    factures_impayees = factures_impayees_qs.count()
    total_facture_impaye = factures_impayees_qs.aggregate(total=Sum('montant_total'))['total'] or Decimal('0.00')
    total_regle_impaye = ReglementFacture.objects.filter(facture__in=factures_impayees_qs).aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0.00')
    montant_impaye = max(total_facture_impaye - total_regle_impaye, Decimal('0.00'))
    total_cautions = Caution.objects.filter(statut__in=('detenue', 'partiellement_remboursee')).aggregate(total=Sum('montant_initial'))['total'] or Decimal('0.00')
    cautions_count = Caution.objects.count()
    demandes_ouvertes = DemandeMaintenance.objects.filter(statut__in=('ouverte', 'en_cours')).count()
    reclamations_ouvertes = Reclamation.objects.filter(statut__in=('ouverte', 'en_cours')).count()

    residences_count = Residence.objects.count()
    batiments_count = Batiment.objects.count()
    etages_count = Etage.objects.count()
    tarifs_count = Tarif.objects.count()
    indispos_count = PeriodeIndisponibilite.objects.count()
    equipements_count = Equipement.objects.count()
    bloc1_total = residences_count + batiments_count + etages_count + TypeLogement.objects.count() + equipements_count + unites_total + tarifs_count + indispos_count + HistoriqueStatut.objects.count()

    universites_count = Universite.objects.count()
    etudiants_count = Etudiant.objects.count()
    garants_count = Garant.objects.count()
    documents_count = Document.objects.count()
    contacts_count = ContactUrgence.objects.count()
    preferences_count = Preference.objects.count()
    bloc2_total = universites_count + etudiants_count + contacts_count + garants_count + candidatures_total + preferences_count + documents_count

    offres_count = Offre.objects.count()
    reservations_total = Reservation.objects.count()
    contrats_total = Contrat.objects.count()
    inspections_count = Inspection.objects.count()
    echeances_count = Echeance.objects.count()
    factures_total = Facture.objects.count()
    paiements_total = Paiement.objects.count()
    bloc3_total = (
        offres_count
        + reservations_total
        + contrats_total
        + inspections_count
        + ElementInventaire.objects.count()
        + VerificationLocation.objects.count()
        + echeances_count
        + factures_total
        + paiements_total
        + ReglementFacture.objects.count()
        + cautions_count
        + Deduction.objects.count()
        + Remboursement.objects.count()
    )

    demandes_total = DemandeMaintenance.objects.count()
    techniciens_count = Technicien.objects.count()
    interventions_count = Intervention.objects.count()
    reclamations_total = Reclamation.objects.count()
    roles_count = Role.objects.count()
    utilisateurs_count = Utilisateur.objects.count()
    personnel_count = Personnel.objects.count()
    bloc4_total = CategorieIncident.objects.count() + demandes_total + techniciens_count + interventions_count + reclamations_total + roles_count + utilisateurs_count + personnel_count

    blocks = [
        {
            'title': '1. Property',
            'summary': 'Residences, buildings, floors, types, amenities, units, rates',
            'total': bloc1_total,
            'badge_class': 'badge-success' if unites_disponibles else 'badge-neutral',
            'highlight': f'{unites_disponibles} unité(s) disponible(s)',
            'url': reverse('accommodation:ui_residences_list'),
            'cta_label': 'View Residences',
            'metrics': [
                {'label': 'Residences', 'value': residences_count},
                {'label': 'Buildings', 'value': batiments_count},
                {'label': 'Units', 'value': unites_total},
                {'label': 'Disponibles', 'value': unites_disponibles},
                {'label': 'Rates', 'value': tarifs_count},
                {'label': 'Unavailability', 'value': indispos_count},
            ],
        },
        {
            'title': '2. Students & Applications',
            'summary': 'Universities, students, contacts, guarantors, applications, documents',
            'total': bloc2_total,
            'badge_class': 'badge-info' if candidatures_en_attente else 'badge-neutral',
            'highlight': f'{candidatures_en_attente} en attente',
            'url': reverse('accommodation:ui_etudiants_list'),
            'cta_label': 'View Students',
            'metrics': [
                {'label': 'Universities', 'value': universites_count},
                {'label': 'Students', 'value': etudiants_count},
                {'label': 'Guarantors', 'value': garants_count},
                {'label': 'Applications', 'value': candidatures_total},
                {'label': 'En attente', 'value': candidatures_en_attente},
                {'label': 'Documents', 'value': documents_count},
            ],
        },
        {
            'title': '3. Bookings & Finance',
            'summary': 'Offers, reservations, contracts, inspections, invoices, payments, deposits',
            'total': bloc3_total,
            'badge_class': 'badge-warning' if factures_impayees else 'badge-success',
            'highlight': f'{factures_impayees} facture(s) impayée(s)',
            'url': reverse('accommodation:ui_reservations_list'),
            'cta_label': 'View Reservations',
            'metrics': [
                {'label': 'Offers', 'value': offres_count},
                {'label': 'Confirmed Res.', 'value': reservations_confirmees},
                {'label': 'Active Contracts', 'value': contrats_actifs},
                {'label': 'Installments', 'value': echeances_count},
                {'label': 'Invoices', 'value': factures_total},
                {'label': 'Payments', 'value': paiements_total},
            ],
        },
        {
            'title': '4. Maintenance & Users',
            'summary': 'Incidents, requests, technicians, interventions, complaints, access',
            'total': bloc4_total,
            'badge_class': 'badge-danger' if demandes_ouvertes else 'badge-success',
            'highlight': f'{demandes_ouvertes} demande(s) ouverte(s)',
            'url': reverse('accommodation:ui_demandes_maintenance_list'),
            'cta_label': 'View Maintenance',
            'metrics': [
                {'label': 'Requests', 'value': demandes_total},
                {'label': 'Open / In Progress', 'value': demandes_ouvertes},
                {'label': 'Technicians', 'value': techniciens_count},
                {'label': 'Interventions', 'value': interventions_count},
                {'label': 'Complaints', 'value': reclamations_total},
                {'label': 'User Accounts', 'value': utilisateurs_count},
            ],
        },
    ]

    return render(
        request,
        'accommodation/dashboard.html',
        {
            'kpis': {
                'unites_disponibles': unites_disponibles,
                'unites_total': unites_total,
                'candidatures_en_attente': candidatures_en_attente,
                'candidatures_total': candidatures_total,
                'reservations_confirmees': reservations_confirmees,
                'contrats_actifs': contrats_actifs,
                'factures_impayees': factures_impayees,
                'montant_impaye': montant_impaye,
                'demandes_ouvertes': demandes_ouvertes,
                'reclamations_ouvertes': reclamations_ouvertes,
                'total_cautions': total_cautions,
                'cautions_count': cautions_count,
            },
            'blocks': blocks,
        },
    )


def login_view(request):
    if request.user.is_authenticated and request.method == 'GET':
        return redirect('accommodation:dashboard' if request.user.is_staff else 'accommodation:portal_dashboard')
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    error = ''
    username = ''
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            messages.success(request, 'Signed in successfully.')
            if user.is_staff and next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)
            return redirect('accommodation:dashboard' if user.is_staff else 'accommodation:portal_dashboard')
        error = "Invalid credentials. Please check your username and password."
    return render(
        request,
        'accommodation/login.html',
        {
            'error': error,
            'username': username,
            'next': next_url,
        },
    )


def register_view(request):
    if request.user.is_authenticated and request.method == 'GET':
        return redirect('accommodation:dashboard' if request.user.is_staff else 'accommodation:portal_dashboard')
    username = ''
    email = ''
    field_errors = {}
    form_errors = []
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')
        password_confirm = request.POST.get('password_confirm', '')
        try:
            user = register_user(username, email, password, password_confirm)
            login(request, user)
            messages.success(request, 'Account created successfully.')
            return redirect('accommodation:portal_dashboard')
        except (ValidationError, ConflitMetierError) as exc:
            field_errors, form_errors = _extract_validation_errors(exc)
    return render(
        request,
        'accommodation/register.html',
        {
            'username': username,
            'email': email,
            'field_errors': field_errors,
            'form_errors': form_errors,
        },
    )


@login_required
def account_view(request):
    return redirect('accommodation:portal_dashboard')


@login_required
def portal_dashboard_view(request):
    student = get_student_for_user(request.user)
    summary = get_student_portal_summary(student)
    recent_applications = student.candidatures.order_by('-date_soumission', '-id_candidature')[:5] if student else []
    recent_requests = student.demandes_maintenance.select_related('categorie').order_by('-date_creation', '-id_demande')[:5] if student else []
    return render(
        request,
        'accommodation/portal/dashboard.html',
        {
            'student': student,
            'summary': summary,
            'recent_applications': recent_applications,
            'recent_requests': recent_requests,
        },
    )


@login_required
def portal_housing_view(request):
    qs = UniteLogement.objects.select_related('etage__batiment__residence', 'type_logement').filter(statut='disponible').order_by('id_unite')
    q = request.GET.get('q', '').strip()
    selected_type = request.GET.get('type', '').strip()
    if q:
        qs = qs.filter(
            Q(numero__icontains=q)
            | Q(etage__batiment__residence__nom__icontains=q)
            | Q(etage__batiment__residence__borough__icontains=q)
        )
    if selected_type.isdigit():
        qs = qs.filter(type_logement_id=int(selected_type))
    return render(
        request,
        'accommodation/portal/housing.html',
        {
            'units': qs,
            'types_logement': TypeLogement.objects.order_by('libelle'),
            'q': q,
            'selected_type': selected_type,
        },
    )


@login_required
def portal_applications_view(request):
    student = get_student_for_user(request.user)
    if request.method == 'POST':
        if student is None:
            messages.error(request, 'Complete your student profile before submitting an application.')
            return redirect('accommodation:portal_profile')
        try:
            date_arrivee = parse_iso_date(request.POST.get('date_arrivee', ''), 'date_arrivee')
            duree = parse_positive_int(request.POST.get('duree_souhaitee', ''), 'duree_souhaitee')
            budget = parse_decimal(request.POST.get('budget', ''), 'budget')
            creer_candidature(etudiant=student, date_arrivee=date_arrivee, duree_souhaitee=duree, budget=budget)
            messages.success(request, 'Application submitted successfully.')
            return redirect('accommodation:portal_applications')
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    applications = student.candidatures.order_by('-date_soumission', '-id_candidature') if student else []
    offers = Offre.objects.select_related('unite_logement', 'candidature').filter(candidature__etudiant=student).order_by('-date_offre', '-id_offre') if student else []
    return render(
        request,
        'accommodation/portal/applications.html',
        {
            'student': student,
            'applications': applications,
            'offers': offers,
        },
    )


@login_required
def portal_contracts_view(request):
    student = get_student_for_user(request.user)
    contracts = Contrat.objects.filter(occupants=student).order_by('-date_creation', '-id_contrat') if student else Contrat.objects.none()
    invoices = Facture.objects.filter(echeance__contrat__in=contracts).order_by('-date_emission', '-id_facture') if student else []
    deposits = Caution.objects.filter(contrat__in=contracts).order_by('-date_reception', '-id_caution') if student else []
    return render(
        request,
        'accommodation/portal/contracts.html',
        {
            'student': student,
            'contracts': contracts,
            'invoices': invoices,
            'deposits': deposits,
        },
    )


@login_required
def portal_support_view(request):
    student = get_student_for_user(request.user)
    if request.method == 'POST':
        if student is None:
            messages.error(request, 'Complete your student profile before submitting requests.')
            return redirect('accommodation:portal_profile')
        form_type = request.POST.get('form_type', '').strip()
        try:
            if form_type == 'maintenance':
                categorie = _resolve_fk(CategorieIncident, request.POST.get('id_categorie'), 'id_categorie')
                creer_demande_maintenance(
                    etudiant=student,
                    categorie=categorie,
                    description=request.POST.get('description', ''),
                    urgence=request.POST.get('urgence', 'normale'),
                )
                messages.success(request, 'Maintenance request submitted.')
            elif form_type == 'complaint':
                creer_reclamation(
                    etudiant=student,
                    objet=request.POST.get('objet', ''),
                    description=request.POST.get('description', ''),
                )
                messages.success(request, 'Complaint submitted.')
            return redirect('accommodation:portal_support')
        except (_NotFoundError, ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    maintenance_requests = student.demandes_maintenance.select_related('categorie').order_by('-date_creation', '-id_demande') if student else []
    complaints = student.reclamations.order_by('-date_creation', '-id_reclamation') if student else []
    return render(
        request,
        'accommodation/portal/support.html',
        {
            'student': student,
            'categories': CategorieIncident.objects.order_by('libelle'),
            'urgence_choices': DemandeMaintenance.URGENCE_CHOICES,
            'maintenance_requests': maintenance_requests,
            'complaints': complaints,
        },
    )


@login_required
def portal_profile_view(request):
    student = get_student_for_user(request.user)
    if request.method == 'POST':
        try:
            univ_raw = request.POST.get('id_universite', '').strip()
            universite = _resolve_fk(Universite, univ_raw, 'id_universite', required=False) if univ_raw else None
            date_debut = parse_iso_date(request.POST.get('date_debut_formation', ''), 'date_debut_formation')
            upsert_student_profile(
                user=request.user,
                nom=request.POST.get('nom', ''),
                prenom=request.POST.get('prenom', ''),
                telephone=request.POST.get('telephone', ''),
                adresse=request.POST.get('adresse', ''),
                numero_etudiant=request.POST.get('numero_etudiant', ''),
                formation=request.POST.get('formation', ''),
                niveau_etude=request.POST.get('niveau_etude', ''),
                date_debut_formation=date_debut,
                universite=universite,
            )
            messages.success(request, 'Student profile saved.')
            return redirect('accommodation:portal_profile')
        except (_NotFoundError, ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return render(
        request,
        'accommodation/portal/profile.html',
        {
            'student': student,
            'universities': Universite.objects.order_by('nom'),
        },
    )


def logout_view(request):
    if request.method == 'POST':
        logout(request)
        messages.info(request, 'You have been signed out.')
        return redirect('accommodation:login')
    return redirect('accommodation:dashboard')


def _residence_field_specs():
    return [
        {'name': 'nom', 'label': 'Name', 'type': 'text', 'required': True, 'placeholder': 'Ex. Camden House'},
        {'name': 'borough', 'label': 'Borough', 'type': 'text', 'required': True, 'placeholder': 'Ex. Camden'},
        {'name': 'adresse', 'label': 'Address', 'type': 'text', 'required': True, 'full_width': True},
        {'name': 'postcode', 'label': 'Postcode', 'type': 'text', 'required': True, 'placeholder': 'Ex. NW1 0JH'},
        {'name': 'telephone', 'label': 'Phone', 'type': 'text', 'required': True},
        {'name': 'email', 'label': 'Email', 'type': 'email', 'required': True},
        {
            'name': 'statut',
            'label': 'Status',
            'type': 'select',
            'required': True,
            'default': 'active',
            'options': Residence.STATUT_CHOICES,
        },
    ]


def ui_residences_list(request):
    qs = Residence.objects.order_by('id_residence')
    q = request.GET.get('q', '').strip()
    statut = request.GET.get('statut', '').strip()
    if q:
        qs = qs.filter(
            Q(nom__icontains=q)
            | Q(adresse__icontains=q)
            | Q(borough__icontains=q)
            | Q(postcode__icontains=q)
            | Q(email__icontains=q)
        )
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for r in qs:
        detail_url = reverse('accommodation:ui_residences_detail', args=[r.id_residence])
        rows.append({
            'cells': [
                {'value': r.nom, 'is_primary': True, 'url': detail_url},
                {'value': r.borough},
                {'value': r.postcode},
                {'value': r.email},
                {'value': r.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(r.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_residences_edit', args=[r.id_residence]),
            'delete_url': reverse('accommodation:ui_residences_delete', args=[r.id_residence]),
        })
    return _render_list(
        request,
        page_title='Residences',
        page_subtitle='Manage London student residences.',
        columns=['Name', 'Borough', 'Postcode', 'Email', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_residences_create'),
        create_label='New Residence',
        search_query=q,
        search_placeholder='Search by name, address, borough, email...',
        filters=[
            {
                'name': 'statut',
                'label': 'Status',
                'value': statut,
                'options': Residence.STATUT_CHOICES,
            }
        ],
        empty_message='No residences recorded yet.',
        topbar_context='1. Property / Résidences',
    )


def ui_residences_create(request):
    return _render_create(
        request,
        page_title='New Residence',
        page_subtitle='Add a student residence to the property portfolio.',
        field_specs=_residence_field_specs(),
        create_fn=lambda d: creer_residence(**d),
        success_url_fn=lambda obj: reverse('accommodation:ui_residences_detail', args=[obj.id_residence]),
        cancel_url=reverse('accommodation:ui_residences_list'),
        success_message='Residence created successfully.',
        form_section_title='Residence Information',
        submit_label='Create Residence',
    )


def ui_residences_detail(request, id_residence):
    residence = get_object_or_404(Residence, pk=id_residence)
    batiments = residence.batiments.order_by('id_batiment')
    tarifs = residence.tarifs.order_by('-date_debut')
    related_sections = [
        {
            'title': 'Buildings',
            'columns': ['Name', 'Address'],
            'has_actions': False,
            'rows': [
                {'cells': [{'value': b.nom}, {'value': b.adresse}]}
                for b in batiments
            ],
            'empty_message': 'No buildings linked to this residence.',
        },
        {
            'title': 'Rates',
            'columns': ['Amount', 'Billing Period', 'Start', 'End', 'Bills included'],
            'has_actions': False,
            'rows': [
                {
                    'cells': [
                        {'value': f'{t.montant} £'},
                        {'value': t.get_periodicite_display()},
                        {'value': serialize_date(t.date_debut)},
                        {'value': serialize_date(t.date_fin) or '—'},
                        {'value': 'Yes' if t.charges_incluses else 'No', 'is_badge': True, 'badge_class': 'badge-success' if t.charges_incluses else 'badge-neutral'},
                    ]
                }
                for t in tarifs
            ],
            'empty_message': 'No rates defined for this residence.',
        },
    ]
    return _render_detail(
        request,
        page_title=residence.nom,
        page_subtitle=f'{residence.adresse}, {residence.borough} {residence.postcode}',
        status_label=residence.get_statut_display(),
        status_badge_class=_badge_class(residence.statut),
        back_url=reverse('accommodation:ui_residences_list'),
        back_label='Back to Residences',
        edit_url=reverse('accommodation:ui_residences_edit', args=[residence.id_residence]),
        delete_url=reverse('accommodation:ui_residences_delete', args=[residence.id_residence]),
        fields=[
            {'label': 'ID', 'value': residence.id_residence},
            {'label': 'Name', 'value': residence.nom},
            {'label': 'Borough', 'value': residence.borough},
            {'label': 'Postcode', 'value': residence.postcode},
            {'label': 'Address', 'value': residence.adresse, 'is_long': True},
            {'label': 'Phone', 'value': residence.telephone},
            {'label': 'Email', 'value': residence.email},
            {'label': 'Status', 'value': residence.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(residence.statut)},
        ],
        related_sections=related_sections,
        topbar_context='1. Property / Résidences',
    )


def ui_residences_edit(request, id_residence):
    residence = get_object_or_404(Residence, pk=id_residence)
    return _render_edit(
        request,
        instance=residence,
        page_title=f'Modifier : {residence.nom}',
        page_subtitle='Update residence information.',
        field_specs=_residence_field_specs(),
        success_url=reverse('accommodation:ui_residences_detail', args=[residence.id_residence]),
        cancel_url=reverse('accommodation:ui_residences_detail', args=[residence.id_residence]),
        success_message='Residence updated successfully.',
        form_section_title='Residence Information',
    )


@staff_required
def ui_database_tools(request):
    counts, total_records = get_database_counts()
    return render(
        request,
        'accommodation/database_tools.html',
        {
            'counts': counts,
            'total_records': total_records,
        },
    )


@staff_required
def ui_database_populate(request):
    if request.method == 'POST':
        try:
            total = populate_test_database()
            messages.success(request, f'Sample database created with {total} records across all 37 models.')
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_database_tools')


@staff_required
def ui_database_reset(request):
    if request.method == 'POST':
        confirm = request.POST.get('confirm', '').strip()
        if confirm != 'RESET':
            messages.error(request, 'Type RESET in uppercase to confirm wiping the database.')
        else:
            deleted = reset_test_database()
            messages.success(request, f'Database reset complete ({deleted} row(s) removed). Login accounts preserved.')
    return redirect('accommodation:ui_database_tools')


def ui_residences_delete(request, id_residence):
    residence = get_object_or_404(Residence, pk=id_residence)
    return _render_delete(
        request,
        instance=residence,
        page_title=f'Supprimer la résidence : {residence.nom}',
        object_label=residence.nom,
        object_details=[
            {'label': 'Borough', 'value': residence.borough},
            {'label': 'Postcode', 'value': residence.postcode},
            {'label': 'Linked buildings', 'value': residence.batiments.count()},
            {'label': 'Linked rates', 'value': residence.tarifs.count()},
        ],
        cancel_url=reverse('accommodation:ui_residences_detail', args=[residence.id_residence]),
        success_url=reverse('accommodation:ui_residences_list'),
        success_message='Residence deleted successfully.',
    )


def _apply_get_defaults(specs, request, mapping):
    for field_name, param_name in mapping.items():
        raw = request.GET.get(param_name, '').strip()
        if not raw:
            continue
        for spec in specs:
            if spec['name'] == field_name:
                spec['default'] = raw
    return specs


def _fk_options(queryset, label_fn=str):
    return [(obj.pk, label_fn(obj)) for obj in queryset]


def _flash_validation_error(request, exc):
    _, errs = _extract_validation_errors(exc)
    messages.error(request, ' '.join(errs))


def _batiment_field_specs():
    return [
        {'name': 'residence', 'label': 'Residence', 'type': 'fk', 'model': Residence, 'required': True, 'options': _fk_options(Residence.objects.order_by('nom'))},
        {'name': 'nom', 'label': 'Building Name', 'type': 'text', 'required': True},
        {'name': 'adresse', 'label': 'Address', 'type': 'text', 'required': True, 'full_width': True},
    ]


def ui_batiments_list(request):
    qs = Batiment.objects.select_related('residence').order_by('id_batiment')
    q = request.GET.get('q', '').strip()
    residence_id = request.GET.get('residence', '').strip()
    if q:
        qs = qs.filter(Q(nom__icontains=q) | Q(adresse__icontains=q) | Q(residence__nom__icontains=q))
    if residence_id.isdigit():
        qs = qs.filter(residence_id=int(residence_id))
    rows = []
    for b in qs:
        detail_url = reverse('accommodation:ui_batiments_detail', args=[b.id_batiment])
        rows.append({
            'cells': [
                {'value': b.nom, 'is_primary': True, 'url': detail_url},
                {'value': b.residence.nom, 'url': reverse('accommodation:ui_residences_detail', args=[b.residence_id])},
                {'value': b.adresse},
                {'value': b.etages.count()},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_batiments_edit', args=[b.id_batiment]),
            'delete_url': reverse('accommodation:ui_batiments_delete', args=[b.id_batiment]),
        })
    return _render_list(
        request,
        page_title='Buildings',
        page_subtitle='Manage buildings attached to residences.',
        columns=['Name', 'Residence', 'Address', 'Floors'],
        rows=rows,
        create_url=reverse('accommodation:ui_batiments_create'),
        create_label='New Building',
        search_query=q,
        search_placeholder='Search by name, address, residence...',
        filters=[{'name': 'residence', 'label': 'Residence', 'value': residence_id, 'options': _fk_options(Residence.objects.order_by('nom'))}],
        empty_message='No buildings recorded.',
        topbar_context='1. Property / Bâtiments',
    )


def ui_batiments_create(request):
    specs = _apply_get_defaults(_batiment_field_specs(), request, {'residence': 'residence'})
    return _render_create(
        request,
        page_title='New Building',
        field_specs=specs,
        create_fn=lambda d: creer_batiment(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_batiments_detail', args=[o.id_batiment]),
        cancel_url=reverse('accommodation:ui_batiments_list'),
        success_message='Building created successfully.',
    )


def ui_batiments_detail(request, id_batiment):
    batiment = get_object_or_404(Batiment.objects.select_related('residence'), pk=id_batiment)
    etages = batiment.etages.order_by('numero', 'id_etage')
    return _render_detail(
        request,
        page_title=batiment.nom,
        page_subtitle=batiment.adresse,
        back_url=reverse('accommodation:ui_batiments_list'),
        back_label='Back to Buildings',
        edit_url=reverse('accommodation:ui_batiments_edit', args=[batiment.id_batiment]),
        delete_url=reverse('accommodation:ui_batiments_delete', args=[batiment.id_batiment]),
        fields=[
            {'label': 'ID', 'value': batiment.id_batiment},
            {'label': 'Residence', 'value': batiment.residence.nom, 'url': reverse('accommodation:ui_residences_detail', args=[batiment.residence_id])},
            {'label': 'Name', 'value': batiment.nom},
            {'label': 'Address', 'value': batiment.adresse, 'is_long': True},
        ],
        related_sections=[
            {
                'title': 'Floors',
                'columns': ['Number', 'Units'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_etages_create')}?batiment={batiment.id_batiment}",
                'create_label': 'Add Floor',
                'rows': [
                    {
                        'cells': [{'value': f'Étage {e.numero}'}, {'value': e.unites.count()}],
                        'detail_url': reverse('accommodation:ui_etages_detail', args=[e.id_etage]),
                        'edit_url': reverse('accommodation:ui_etages_edit', args=[e.id_etage]),
                    }
                    for e in etages
                ],
                'empty_message': 'No floors in this building.',
            }
        ],
        topbar_context='1. Property / Bâtiments',
    )


def ui_batiments_edit(request, id_batiment):
    batiment = get_object_or_404(Batiment, pk=id_batiment)
    return _render_edit(
        request,
        instance=batiment,
        page_title=f'Modifier : {batiment.nom}',
        field_specs=_batiment_field_specs(),
        success_url=reverse('accommodation:ui_batiments_detail', args=[batiment.id_batiment]),
        cancel_url=reverse('accommodation:ui_batiments_detail', args=[batiment.id_batiment]),
    )


def ui_batiments_delete(request, id_batiment):
    batiment = get_object_or_404(Batiment, pk=id_batiment)
    return _render_delete(
        request,
        instance=batiment,
        page_title=f'Supprimer le bâtiment : {batiment.nom}',
        object_label=str(batiment),
        object_details=[{'label': 'Linked floors', 'value': batiment.etages.count()}],
        cancel_url=reverse('accommodation:ui_batiments_detail', args=[batiment.id_batiment]),
        success_url=reverse('accommodation:ui_batiments_list'),
    )


def _etage_field_specs():
    return [
        {'name': 'batiment', 'label': 'Building', 'type': 'fk', 'model': Batiment, 'required': True, 'options': _fk_options(Batiment.objects.select_related('residence').order_by('id_batiment'))},
        {'name': 'numero', 'label': "Floor Number", 'type': 'number', 'number_mode': 'int', 'required': True},
    ]


def ui_etages_list(request):
    qs = Etage.objects.select_related('batiment__residence').order_by('batiment_id', 'numero')
    batiment_id = request.GET.get('batiment', '').strip()
    if batiment_id.isdigit():
        qs = qs.filter(batiment_id=int(batiment_id))
    rows = []
    for e in qs:
        detail_url = reverse('accommodation:ui_etages_detail', args=[e.id_etage])
        rows.append({
            'cells': [
                {'value': f'Étage {e.numero}', 'is_primary': True, 'url': detail_url},
                {'value': str(e.batiment), 'url': reverse('accommodation:ui_batiments_detail', args=[e.batiment_id])},
                {'value': e.unites.count()},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_etages_edit', args=[e.id_etage]),
            'delete_url': reverse('accommodation:ui_etages_delete', args=[e.id_etage]),
        })
    return _render_list(
        request,
        page_title='Floors',
        page_subtitle='Floors by building.',
        columns=['Floor', 'Building', 'Units'],
        rows=rows,
        create_url=reverse('accommodation:ui_etages_create'),
        create_label='New Floor',
        filters=[{'name': 'batiment', 'label': 'Building', 'value': batiment_id, 'options': _fk_options(Batiment.objects.select_related('residence').order_by('id_batiment'))}],
        empty_message='No floors recorded.',
        topbar_context='1. Property / Étages',
    )


def ui_etages_create(request):
    specs = _apply_get_defaults(_etage_field_specs(), request, {'batiment': 'batiment'})
    return _render_create(
        request,
        page_title='New Floor',
        field_specs=specs,
        create_fn=lambda d: creer_etage(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_etages_detail', args=[o.id_etage]),
        cancel_url=reverse('accommodation:ui_etages_list'),
        success_message='Floor created successfully.',
    )


def ui_etages_detail(request, id_etage):
    etage = get_object_or_404(Etage.objects.select_related('batiment__residence'), pk=id_etage)
    unites = etage.unites.select_related('type_logement').order_by('numero')
    return _render_detail(
        request,
        page_title=f'Étage {etage.numero}',
        page_subtitle=str(etage.batiment),
        back_url=reverse('accommodation:ui_etages_list'),
        back_label='Back to Floors',
        edit_url=reverse('accommodation:ui_etages_edit', args=[etage.id_etage]),
        delete_url=reverse('accommodation:ui_etages_delete', args=[etage.id_etage]),
        fields=[
            {'label': 'ID', 'value': etage.id_etage},
            {'label': 'Building', 'value': str(etage.batiment), 'url': reverse('accommodation:ui_batiments_detail', args=[etage.batiment_id])},
            {'label': 'Number', 'value': etage.numero},
        ],
        related_sections=[
            {
                'title': 'Housing Units',
                'columns': ['Number', 'Type', 'Capacity', 'Status'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_unites_create')}?etage={etage.id_etage}",
                'create_label': 'Add Unit',
                'rows': [
                    {
                        'cells': [
                            {'value': u.numero},
                            {'value': u.type_logement.libelle},
                            {'value': u.capacite},
                            {'value': u.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(u.statut)},
                        ],
                        'detail_url': reverse('accommodation:ui_unites_detail', args=[u.id_unite]),
                        'edit_url': reverse('accommodation:ui_unites_edit', args=[u.id_unite]),
                    }
                    for u in unites
                ],
                'empty_message': 'No units on this floor.',
            }
        ],
        topbar_context='1. Property / Étages',
    )


def ui_etages_edit(request, id_etage):
    etage = get_object_or_404(Etage, pk=id_etage)
    return _render_edit(
        request,
        instance=etage,
        page_title=f'Modifier : Étage {etage.numero}',
        field_specs=_etage_field_specs(),
        success_url=reverse('accommodation:ui_etages_detail', args=[etage.id_etage]),
        cancel_url=reverse('accommodation:ui_etages_detail', args=[etage.id_etage]),
    )


def ui_etages_delete(request, id_etage):
    etage = get_object_or_404(Etage, pk=id_etage)
    return _render_delete(
        request,
        instance=etage,
        page_title=f'Supprimer : Étage {etage.numero}',
        object_label=str(etage),
        object_details=[{'label': 'Linked units', 'value': etage.unites.count()}],
        cancel_url=reverse('accommodation:ui_etages_detail', args=[etage.id_etage]),
        success_url=reverse('accommodation:ui_etages_list'),
    )


def _type_logement_field_specs():
    return [
        {'name': 'libelle', 'label': 'Label', 'type': 'text', 'required': True, 'placeholder': 'Ex. Studio'},
        {'name': 'capacite_max', 'label': 'Maximum Capacity', 'type': 'number', 'number_mode': 'positive', 'required': True},
    ]


def ui_types_logement_list(request):
    qs = TypeLogement.objects.order_by('id_type')
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(libelle__icontains=q)
    rows = []
    for t in qs:
        detail_url = reverse('accommodation:ui_types_logement_detail', args=[t.id_type])
        rows.append({
            'cells': [{'value': t.libelle, 'is_primary': True, 'url': detail_url}, {'value': t.capacite_max}, {'value': t.unites.count()}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_types_logement_edit', args=[t.id_type]),
            'delete_url': reverse('accommodation:ui_types_logement_delete', args=[t.id_type]),
        })
    return _render_list(
        request,
        page_title='Accommodation Types',
        page_subtitle='Categories and maximum allowed capacities.',
        columns=['Label', 'Max Capacity', 'Units'],
        rows=rows,
        create_url=reverse('accommodation:ui_types_logement_create'),
        create_label='New Type',
        search_query=q,
        search_placeholder='Search by label...',
        empty_message='No accommodation types recorded.',
        topbar_context='1. Property / Accommodation Types',
    )


def ui_types_logement_create(request):
    return _render_create(
        request,
        page_title='New Accommodation Type',
        field_specs=_type_logement_field_specs(),
        create_fn=lambda d: creer_type_logement(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_types_logement_detail', args=[o.id_type]),
        cancel_url=reverse('accommodation:ui_types_logement_list'),
        success_message='Accommodation type created successfully.',
    )


def ui_types_logement_detail(request, id_type):
    t = get_object_or_404(TypeLogement, pk=id_type)
    return _render_detail(
        request,
        page_title=t.libelle,
        back_url=reverse('accommodation:ui_types_logement_list'),
        back_label='Back to Types',
        edit_url=reverse('accommodation:ui_types_logement_edit', args=[t.id_type]),
        delete_url=reverse('accommodation:ui_types_logement_delete', args=[t.id_type]),
        fields=[
            {'label': 'ID', 'value': t.id_type},
            {'label': 'Label', 'value': t.libelle},
            {'label': 'Maximum Capacity', 'value': t.capacite_max},
        ],
        related_sections=[
            {
                'title': 'Units of this type',
                'columns': ['Number', 'Floor', 'Capacity', 'Status'],
                'has_actions': True,
                'rows': [
                    {
                        'cells': [
                            {'value': u.numero},
                            {'value': str(u.etage)},
                            {'value': u.capacite},
                            {'value': u.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(u.statut)},
                        ],
                        'detail_url': reverse('accommodation:ui_unites_detail', args=[u.id_unite]),
                    }
                    for u in t.unites.select_related('etage__batiment__residence').order_by('numero')
                ],
                'empty_message': 'No units linked to this type.',
            }
        ],
        topbar_context='1. Property / Accommodation Types',
    )


def ui_types_logement_edit(request, id_type):
    t = get_object_or_404(TypeLogement, pk=id_type)
    return _render_edit(
        request,
        instance=t,
        page_title=f'Modifier : {t.libelle}',
        field_specs=_type_logement_field_specs(),
        success_url=reverse('accommodation:ui_types_logement_detail', args=[t.id_type]),
        cancel_url=reverse('accommodation:ui_types_logement_detail', args=[t.id_type]),
        conflict_message='An accommodation type with this label already exists.',
    )


def ui_types_logement_delete(request, id_type):
    t = get_object_or_404(TypeLogement, pk=id_type)
    return _render_delete(
        request,
        instance=t,
        page_title=f'Supprimer le type : {t.libelle}',
        object_label=t.libelle,
        object_details=[{'label': 'Linked units', 'value': t.unites.count()}],
        cancel_url=reverse('accommodation:ui_types_logement_detail', args=[t.id_type]),
        success_url=reverse('accommodation:ui_types_logement_list'),
    )


def _equipement_field_specs():
    return [
        {'name': 'nom', 'label': "Amenity Name", 'type': 'text', 'required': True},
        {'name': 'description', 'label': 'Description', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_equipements_list(request):
    qs = Equipement.objects.order_by('id_equipement')
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(nom__icontains=q) | Q(description__icontains=q))
    rows = []
    for eq in qs:
        detail_url = reverse('accommodation:ui_equipements_detail', args=[eq.id_equipement])
        rows.append({
            'cells': [{'value': eq.nom, 'is_primary': True, 'url': detail_url}, {'value': eq.description or '—'}, {'value': eq.unites.count()}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_equipements_edit', args=[eq.id_equipement]),
            'delete_url': reverse('accommodation:ui_equipements_delete', args=[eq.id_equipement]),
        })
    return _render_list(
        request,
        page_title='Amenities',
        page_subtitle='Catalog of amenities available in units.',
        columns=['Name', 'Description', 'Equipped Units'],
        rows=rows,
        create_url=reverse('accommodation:ui_equipements_create'),
        create_label='New Amenity',
        search_query=q,
        search_placeholder='Search by name or description...',
        empty_message='No amenities recorded.',
        topbar_context='1. Property / Amenities',
    )


def ui_equipements_create(request):
    return _render_create(
        request,
        page_title='New Amenity',
        field_specs=_equipement_field_specs(),
        create_fn=lambda d: creer_equipement(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_equipements_detail', args=[o.id_equipement]),
        cancel_url=reverse('accommodation:ui_equipements_list'),
        success_message='Amenity created successfully.',
    )


def ui_equipements_detail(request, id_equipement):
    eq = get_object_or_404(Equipement, pk=id_equipement)
    return _render_detail(
        request,
        page_title=eq.nom,
        back_url=reverse('accommodation:ui_equipements_list'),
        back_label='Back to Amenities',
        edit_url=reverse('accommodation:ui_equipements_edit', args=[eq.id_equipement]),
        delete_url=reverse('accommodation:ui_equipements_delete', args=[eq.id_equipement]),
        fields=[
            {'label': 'ID', 'value': eq.id_equipement},
            {'label': 'Name', 'value': eq.nom},
            {'label': 'Description', 'value': eq.description, 'is_long': True},
        ],
        topbar_context='1. Property / Amenities',
    )


def ui_equipements_edit(request, id_equipement):
    eq = get_object_or_404(Equipement, pk=id_equipement)
    return _render_edit(
        request,
        instance=eq,
        page_title=f'Modifier : {eq.nom}',
        field_specs=_equipement_field_specs(),
        success_url=reverse('accommodation:ui_equipements_detail', args=[eq.id_equipement]),
        cancel_url=reverse('accommodation:ui_equipements_detail', args=[eq.id_equipement]),
        conflict_message='An amenity with this name already exists.',
    )


def ui_equipements_delete(request, id_equipement):
    eq = get_object_or_404(Equipement, pk=id_equipement)
    return _render_delete(
        request,
        instance=eq,
        page_title=f"Supprimer l'équipement : {eq.nom}",
        object_label=eq.nom,
        cancel_url=reverse('accommodation:ui_equipements_detail', args=[eq.id_equipement]),
        success_url=reverse('accommodation:ui_equipements_list'),
    )


def _unite_field_specs():
    return [
        {'name': 'etage', 'label': 'Floor', 'type': 'fk', 'model': Etage, 'required': True, 'options': _fk_options(Etage.objects.select_related('batiment__residence').order_by('id_etage'))},
        {'name': 'type_logement', 'label': 'Accommodation Type', 'type': 'fk', 'model': TypeLogement, 'required': True, 'options': _fk_options(TypeLogement.objects.order_by('libelle'))},
        {'name': 'numero', 'label': "Number d'unité", 'type': 'text', 'required': True},
        {'name': 'capacite', 'label': 'Capacity (occupants)', 'type': 'number', 'number_mode': 'positive', 'required': True},
        {'name': 'superficie', 'label': 'Area (m²)', 'type': 'decimal', 'required': True},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'disponible', 'options': UniteLogement.STATUT_CHOICES},
        {'name': 'salle_bain_privee', 'label': 'Private Bathroom', 'type': 'checkbox', 'required': False},
        {'name': 'accessibilite', 'label': 'Wheelchair Accessible', 'type': 'checkbox', 'required': False},
        {'name': 'equipements', 'label': 'Amenities', 'type': 'multiselect', 'model': Equipement, 'required': False, 'full_width': True, 'options': _fk_options(Equipement.objects.order_by('nom'))},
        {'name': 'mobilier', 'label': 'Furniture', 'type': 'textarea', 'required': False, 'full_width': True},
        {'name': 'description', 'label': 'Description', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_unites_list(request):
    qs = UniteLogement.objects.select_related('etage__batiment__residence', 'type_logement').order_by('id_unite')
    q = request.GET.get('q', '').strip()
    statut = request.GET.get('statut', '').strip()
    if q:
        qs = qs.filter(Q(numero__icontains=q) | Q(type_logement__libelle__icontains=q) | Q(etage__batiment__residence__nom__icontains=q))
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for u in qs:
        detail_url = reverse('accommodation:ui_unites_detail', args=[u.id_unite])
        rows.append({
            'cells': [
                {'value': u.numero, 'is_primary': True, 'url': detail_url},
                {'value': u.etage.batiment.residence.nom},
                {'value': u.type_logement.libelle},
                {'value': u.capacite},
                {'value': f'{u.superficie} m²'},
                {'value': u.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(u.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_unites_edit', args=[u.id_unite]),
            'delete_url': reverse('accommodation:ui_unites_delete', args=[u.id_unite]),
        })
    return _render_list(
        request,
        page_title='Housing Units',
        page_subtitle='Manage rooms, studios, and apartments.',
        columns=['Number', 'Residence', 'Type', 'Capacity', 'Area', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_unites_create'),
        create_label='New Unit',
        search_query=q,
        search_placeholder='Search by number, type, residence...',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': UniteLogement.STATUT_CHOICES}],
        empty_message='No housing units recorded.',
        topbar_context='1. Property / Housing Units',
    )


def ui_unites_create(request):
    specs = _apply_get_defaults(_unite_field_specs(), request, {'etage': 'etage', 'type_logement': 'type_logement'})
    return _render_create(
        request,
        page_title='New Housing Unit',
        field_specs=specs,
        create_fn=lambda d: creer_unite_logement(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_unites_detail', args=[o.id_unite]),
        cancel_url=reverse('accommodation:ui_unites_list'),
        success_message='Unit created successfully.',
    )


def ui_unites_detail(request, id_unite):
    unite = get_object_or_404(UniteLogement.objects.select_related('etage__batiment__residence', 'type_logement'), pk=id_unite)
    historiques = unite.historiques_statut.order_by('-date_changement', '-id_historique')
    indispos = unite.periodes_indisponibilite.order_by('-date_debut')
    reservations = unite.reservations.order_by('-date_arrivee')
    equipements = unite.equipements.order_by('nom')
    return _render_detail(
        request,
        page_title=f'Unité {unite.numero}',
        page_subtitle=str(unite.etage),
        status_label=unite.get_statut_display(),
        status_badge_class=_badge_class(unite.statut),
        back_url=reverse('accommodation:ui_unites_list'),
        back_label='Back to Units',
        edit_url=reverse('accommodation:ui_unites_edit', args=[unite.id_unite]),
        delete_url=reverse('accommodation:ui_unites_delete', args=[unite.id_unite]),
        template_name='accommodation/bloc1/unite_detail.html',
        extra_context={'unite': unite, 'statut_choices': UniteLogement.STATUT_CHOICES},
        fields=[
            {'label': 'ID', 'value': unite.id_unite},
            {'label': 'Floor', 'value': str(unite.etage), 'url': reverse('accommodation:ui_etages_detail', args=[unite.etage_id])},
            {'label': 'Type', 'value': unite.type_logement.libelle, 'url': reverse('accommodation:ui_types_logement_detail', args=[unite.type_logement_id])},
            {'label': 'Capacity', 'value': unite.capacite},
            {'label': 'Area', 'value': f'{unite.superficie} m²'},
            {'label': 'Private Bathroom', 'value': 'Yes' if unite.salle_bain_privee else 'No'},
            {'label': 'Wheelchair Accessible', 'value': 'Yes' if unite.accessibilite else 'No'},
            {'label': 'Status', 'value': unite.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(unite.statut)},
            {'label': 'Furniture', 'value': unite.mobilier, 'is_long': True},
            {'label': 'Description', 'value': unite.description, 'is_long': True},
        ],
        related_sections=[
            {
                'title': 'Amenities',
                'columns': ['Name', 'Description'],
                'has_actions': True,
                'rows': [{'cells': [{'value': eq.nom}, {'value': eq.description or '—'}], 'detail_url': reverse('accommodation:ui_equipements_detail', args=[eq.id_equipement])} for eq in equipements],
                'empty_message': 'No amenities assigned.',
            },
            {
                'title': "Unavailability Periods",
                'columns': ['Start', 'End', 'Reason'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_periodes_indisponibilite_create')}?unite={unite.id_unite}",
                'create_label': 'Add',
                'rows': [{'cells': [{'value': serialize_date(p.date_debut)}, {'value': serialize_date(p.date_fin)}, {'value': p.motif}], 'detail_url': reverse('accommodation:ui_periodes_indisponibilite_detail', args=[p.id_periode])} for p in indispos],
                'empty_message': "No unavailability periods.",
            },
            {
                'title': 'Reservations',
                'columns': ['Check-in', 'Check-out', 'Status'],
                'has_actions': True,
                'rows': [{'cells': [{'value': serialize_date(r.date_arrivee)}, {'value': serialize_date(r.date_depart)}, {'value': r.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(r.statut)}], 'detail_url': reverse('accommodation:ui_reservations_detail', args=[r.id_reservation])} for r in reservations],
                'empty_message': 'No reservations for this unit.',
            },
            {
                'title': 'Status History',
                'columns': ['Previous Status', 'New Status', 'Date'],
                'has_actions': True,
                'rows': [{'cells': [{'value': h.ancien_statut}, {'value': h.nouveau_statut, 'is_badge': True, 'badge_class': _badge_class(h.nouveau_statut)}, {'value': serialize_datetime(h.date_changement)}], 'detail_url': reverse('accommodation:ui_historiques_statut_detail', args=[h.id_historique])} for h in historiques],
                'empty_message': 'No status changes recorded.',
            },
        ],
        topbar_context='1. Property / Housing Units',
    )


def ui_unites_statut(request, id_unite):
    unite = get_object_or_404(UniteLogement, pk=id_unite)
    if request.method == 'POST':
        try:
            changer_statut_unite(unite, request.POST.get('statut', '').strip())
            messages.success(request, 'Unit status updated and logged.')
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_unites_detail', id_unite=unite.id_unite)


def ui_unites_edit(request, id_unite):
    unite = get_object_or_404(UniteLogement, pk=id_unite)
    return _render_edit(
        request,
        instance=unite,
        page_title=f'Modifier : Unité {unite.numero}',
        field_specs=_unite_field_specs(),
        success_url=reverse('accommodation:ui_unites_detail', args=[unite.id_unite]),
        cancel_url=reverse('accommodation:ui_unites_detail', args=[unite.id_unite]),
    )


def ui_unites_delete(request, id_unite):
    unite = get_object_or_404(UniteLogement, pk=id_unite)
    return _render_delete(
        request,
        instance=unite,
        page_title=f'Supprimer : Unité {unite.numero}',
        object_label=str(unite),
        cancel_url=reverse('accommodation:ui_unites_detail', args=[unite.id_unite]),
        success_url=reverse('accommodation:ui_unites_list'),
    )


def _tarif_field_specs():
    return [
        {'name': 'residence', 'label': 'Residence', 'type': 'fk', 'model': Residence, 'required': True, 'options': _fk_options(Residence.objects.order_by('nom'))},
        {'name': 'montant', 'label': 'Amount (£)', 'type': 'decimal', 'required': True},
        {'name': 'periodicite', 'label': 'Billing Period', 'type': 'select', 'required': True, 'default': 'mensuel', 'options': Tarif.PERIODICITE_CHOICES},
        {'name': 'date_debut', 'label': 'Start Date', 'type': 'date', 'required': True, 'default': timezone.localdate().isoformat()},
        {'name': 'date_fin', 'label': 'End Date', 'type': 'date', 'required': False},
        {'name': 'charges_incluses', 'label': 'Bills included', 'type': 'checkbox', 'required': False},
    ]


def ui_tarifs_list(request):
    qs = Tarif.objects.select_related('residence').order_by('-date_debut', 'id_tarif')
    residence_id = request.GET.get('residence', '').strip()
    if residence_id.isdigit():
        qs = qs.filter(residence_id=int(residence_id))
    rows = []
    for t in qs:
        detail_url = reverse('accommodation:ui_tarifs_detail', args=[t.id_tarif])
        rows.append({
            'cells': [
                {'value': t.residence.nom, 'is_primary': True, 'url': detail_url},
                {'value': f'{t.montant} £'},
                {'value': t.get_periodicite_display()},
                {'value': serialize_date(t.date_debut)},
                {'value': serialize_date(t.date_fin) or '—'},
                {'value': 'Yes' if t.charges_incluses else 'No', 'is_badge': True, 'badge_class': 'badge-success' if t.charges_incluses else 'badge-neutral'},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_tarifs_edit', args=[t.id_tarif]),
            'delete_url': reverse('accommodation:ui_tarifs_delete', args=[t.id_tarif]),
        })
    return _render_list(
        request,
        page_title='Rates',
        page_subtitle='Rate schedule by residence.',
        columns=['Residence', 'Amount', 'Billing Period', 'Start', 'End', 'Bills'],
        rows=rows,
        create_url=reverse('accommodation:ui_tarifs_create'),
        create_label='New Rate',
        filters=[{'name': 'residence', 'label': 'Residence', 'value': residence_id, 'options': _fk_options(Residence.objects.order_by('nom'))}],
        empty_message='No rates recorded.',
        topbar_context='1. Property / Rates',
    )


def ui_tarifs_create(request):
    specs = _apply_get_defaults(_tarif_field_specs(), request, {'residence': 'residence'})
    return _render_create(
        request,
        page_title='New Rate',
        field_specs=specs,
        create_fn=lambda d: creer_tarif(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_tarifs_detail', args=[o.id_tarif]),
        cancel_url=reverse('accommodation:ui_tarifs_list'),
        success_message='Rate created successfully.',
    )


def ui_tarifs_detail(request, id_tarif):
    t = get_object_or_404(Tarif.objects.select_related('residence'), pk=id_tarif)
    return _render_detail(
        request,
        page_title=f'Tarif #{t.id_tarif}',
        back_url=reverse('accommodation:ui_tarifs_list'),
        back_label='Back to Rates',
        edit_url=reverse('accommodation:ui_tarifs_edit', args=[t.id_tarif]),
        delete_url=reverse('accommodation:ui_tarifs_delete', args=[t.id_tarif]),
        fields=[
            {'label': 'Residence', 'value': t.residence.nom, 'url': reverse('accommodation:ui_residences_detail', args=[t.residence_id])},
            {'label': 'Amount', 'value': f'{t.montant} £'},
            {'label': 'Billing Period', 'value': t.get_periodicite_display()},
            {'label': 'Start', 'value': serialize_date(t.date_debut)},
            {'label': 'End', 'value': serialize_date(t.date_fin) or '—'},
            {'label': 'Bills included', 'value': 'Yes' if t.charges_incluses else 'No'},
        ],
        topbar_context='1. Property / Rates',
    )


def ui_tarifs_edit(request, id_tarif):
    t = get_object_or_404(Tarif, pk=id_tarif)
    return _render_edit(
        request,
        instance=t,
        page_title=f'Modifier le tarif #{t.id_tarif}',
        field_specs=_tarif_field_specs(),
        success_url=reverse('accommodation:ui_tarifs_detail', args=[t.id_tarif]),
        cancel_url=reverse('accommodation:ui_tarifs_detail', args=[t.id_tarif]),
    )


def ui_tarifs_delete(request, id_tarif):
    t = get_object_or_404(Tarif, pk=id_tarif)
    return _render_delete(
        request,
        instance=t,
        page_title=f'Supprimer le tarif #{t.id_tarif}',
        object_label=str(t),
        cancel_url=reverse('accommodation:ui_tarifs_detail', args=[t.id_tarif]),
        success_url=reverse('accommodation:ui_tarifs_list'),
    )


def _periode_field_specs():
    return [
        {'name': 'unite_logement', 'label': 'Housing Unit', 'type': 'fk', 'model': UniteLogement, 'required': True, 'options': _fk_options(UniteLogement.objects.order_by('numero'))},
        {'name': 'date_debut', 'label': 'Start Date', 'type': 'date', 'required': True},
        {'name': 'date_fin', 'label': 'End Date', 'type': 'date', 'required': True},
        {'name': 'motif', 'label': 'Reason', 'type': 'text', 'required': True, 'full_width': True},
    ]


def ui_periodes_indisponibilite_list(request):
    qs = PeriodeIndisponibilite.objects.select_related('unite_logement').order_by('-date_debut')
    unite_id = request.GET.get('unite', '').strip()
    if unite_id.isdigit():
        qs = qs.filter(unite_logement_id=int(unite_id))
    rows = []
    for p in qs:
        detail_url = reverse('accommodation:ui_periodes_indisponibilite_detail', args=[p.id_periode])
        rows.append({
            'cells': [
                {'value': str(p.unite_logement), 'is_primary': True, 'url': detail_url},
                {'value': serialize_date(p.date_debut)},
                {'value': serialize_date(p.date_fin)},
                {'value': p.motif},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_periodes_indisponibilite_edit', args=[p.id_periode]),
            'delete_url': reverse('accommodation:ui_periodes_indisponibilite_delete', args=[p.id_periode]),
        })
    return _render_list(
        request,
        page_title="Unavailability Periods",
        page_subtitle='Temporary blocks preventing confirmed reservations.',
        columns=['Unit', 'Start', 'End', 'Reason'],
        rows=rows,
        create_url=reverse('accommodation:ui_periodes_indisponibilite_create'),
        create_label='New Period',
        filters=[{'name': 'unite', 'label': 'Unit', 'value': unite_id, 'options': _fk_options(UniteLogement.objects.order_by('numero'))}],
        empty_message="No unavailability periods.",
        topbar_context="1. Property / Unavailability Periods",
    )


def ui_periodes_indisponibilite_create(request):
    specs = _apply_get_defaults(_periode_field_specs(), request, {'unite_logement': 'unite'})
    return _render_create(
        request,
        page_title="New Unavailability Period",
        field_specs=specs,
        create_fn=lambda d: creer_periode_indisponibilite(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_periodes_indisponibilite_detail', args=[o.id_periode]),
        cancel_url=reverse('accommodation:ui_periodes_indisponibilite_list'),
        success_message="Unavailability period created.",
    )


def ui_periodes_indisponibilite_detail(request, id_periode):
    p = get_object_or_404(PeriodeIndisponibilite.objects.select_related('unite_logement'), pk=id_periode)
    return _render_detail(
        request,
        page_title=f'Indisponibilité #{p.id_periode}',
        back_url=reverse('accommodation:ui_periodes_indisponibilite_list'),
        back_label='Back',
        edit_url=reverse('accommodation:ui_periodes_indisponibilite_edit', args=[p.id_periode]),
        delete_url=reverse('accommodation:ui_periodes_indisponibilite_delete', args=[p.id_periode]),
        fields=[
            {'label': 'Unit', 'value': str(p.unite_logement), 'url': reverse('accommodation:ui_unites_detail', args=[p.unite_logement_id])},
            {'label': 'Start', 'value': serialize_date(p.date_debut)},
            {'label': 'End', 'value': serialize_date(p.date_fin)},
            {'label': 'Reason', 'value': p.motif, 'is_long': True},
        ],
        topbar_context="1. Property / Unavailability Periods",
    )


def ui_periodes_indisponibilite_edit(request, id_periode):
    p = get_object_or_404(PeriodeIndisponibilite, pk=id_periode)
    return _render_edit(
        request,
        instance=p,
        page_title=f"Modifier l'indisponibilité #{p.id_periode}",
        field_specs=_periode_field_specs(),
        success_url=reverse('accommodation:ui_periodes_indisponibilite_detail', args=[p.id_periode]),
        cancel_url=reverse('accommodation:ui_periodes_indisponibilite_detail', args=[p.id_periode]),
    )


def ui_periodes_indisponibilite_delete(request, id_periode):
    p = get_object_or_404(PeriodeIndisponibilite, pk=id_periode)
    return _render_delete(
        request,
        instance=p,
        page_title=f"Supprimer l'indisponibilité #{p.id_periode}",
        object_label=str(p),
        cancel_url=reverse('accommodation:ui_periodes_indisponibilite_detail', args=[p.id_periode]),
        success_url=reverse('accommodation:ui_periodes_indisponibilite_list'),
    )


def ui_historiques_statut_list(request):
    qs = HistoriqueStatut.objects.select_related('unite_logement').order_by('-date_changement', '-id_historique')
    unite_id = request.GET.get('unite', '').strip()
    if unite_id.isdigit():
        qs = qs.filter(unite_logement_id=int(unite_id))
    rows = []
    for h in qs:
        detail_url = reverse('accommodation:ui_historiques_statut_detail', args=[h.id_historique])
        rows.append({
            'cells': [
                {'value': str(h.unite_logement), 'is_primary': True, 'url': detail_url},
                {'value': h.ancien_statut},
                {'value': h.nouveau_statut, 'is_badge': True, 'badge_class': _badge_class(h.nouveau_statut)},
                {'value': serialize_datetime(h.date_changement)},
            ],
            'detail_url': detail_url,
        })
    return _render_list(
        request,
        page_title='Status Histories',
        page_subtitle='Read-only log of unit status changes.',
        columns=['Unit', 'Previous Status', 'New Status', 'Date'],
        rows=rows,
        filters=[{'name': 'unite', 'label': 'Unit', 'value': unite_id, 'options': _fk_options(UniteLogement.objects.order_by('numero'))}],
        empty_message='No history recorded.',
        topbar_context='1. Property / Status Histories',
    )


def ui_historiques_statut_detail(request, id_historique):
    h = get_object_or_404(HistoriqueStatut.objects.select_related('unite_logement'), pk=id_historique)
    return _render_detail(
        request,
        page_title=f'Historique #{h.id_historique}',
        back_url=reverse('accommodation:ui_historiques_statut_list'),
        back_label='Back to Histories',
        fields=[
            {'label': 'Unit', 'value': str(h.unite_logement), 'url': reverse('accommodation:ui_unites_detail', args=[h.unite_logement_id])},
            {'label': 'Previous Status', 'value': h.ancien_statut},
            {'label': 'New Status', 'value': h.nouveau_statut, 'is_badge': True, 'badge_class': _badge_class(h.nouveau_statut)},
            {'label': 'Change Date', 'value': serialize_datetime(h.date_changement)},
        ],
        topbar_context='1. Property / Status Histories',
    )


def _universite_field_specs():
    return [
        {'name': 'nom', 'label': "University Name", 'type': 'text', 'required': True},
        {'name': 'site_web', 'label': 'Website', 'type': 'url', 'required': False},
        {'name': 'adresse', 'label': 'Address', 'type': 'text', 'required': True, 'full_width': True},
    ]


def ui_universites_list(request):
    qs = Universite.objects.order_by('nom')
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(nom__icontains=q) | Q(adresse__icontains=q))
    rows = []
    for u in qs:
        detail_url = reverse('accommodation:ui_universites_detail', args=[u.id_universite])
        rows.append({
            'cells': [{'value': u.nom, 'is_primary': True, 'url': detail_url}, {'value': u.adresse}, {'value': u.site_web or '—'}, {'value': u.etudiants.count()}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_universites_edit', args=[u.id_universite]),
            'delete_url': reverse('accommodation:ui_universites_delete', args=[u.id_universite]),
        })
    return _render_list(
        request,
        page_title='Universities',
        page_subtitle='Partner universities attended by students.',
        columns=['Name', 'Address', 'Website', 'Students'],
        rows=rows,
        create_url=reverse('accommodation:ui_universites_create'),
        create_label='New University',
        search_query=q,
        search_placeholder='Search by name or address...',
        empty_message='No universities recorded.',
        topbar_context='2. Students / Universities',
    )


def ui_universites_create(request):
    return _render_create(
        request,
        page_title='New University',
        field_specs=_universite_field_specs(),
        create_fn=lambda d: creer_universite(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_universites_detail', args=[o.id_universite]),
        cancel_url=reverse('accommodation:ui_universites_list'),
        success_message='University created successfully.',
    )


def ui_universites_detail(request, id_universite):
    u = get_object_or_404(Universite, pk=id_universite)
    return _render_detail(
        request,
        page_title=u.nom,
        back_url=reverse('accommodation:ui_universites_list'),
        back_label='Back to Universities',
        edit_url=reverse('accommodation:ui_universites_edit', args=[u.id_universite]),
        delete_url=reverse('accommodation:ui_universites_delete', args=[u.id_universite]),
        fields=[
            {'label': 'ID', 'value': u.id_universite},
            {'label': 'Name', 'value': u.nom},
            {'label': 'Website', 'value': u.site_web or '—'},
            {'label': 'Address', 'value': u.adresse, 'is_long': True},
        ],
        related_sections=[
            {
                'title': 'Enrolled Students',
                'columns': ['Name', 'Number', 'Program', 'Email'],
                'has_actions': True,
                'rows': [
                    {'cells': [{'value': f'{e.prenom} {e.nom}'}, {'value': e.numero_etudiant}, {'value': e.formation}, {'value': e.email}], 'detail_url': reverse('accommodation:ui_etudiants_detail', args=[e.id_etudiant])}
                    for e in u.etudiants.order_by('nom', 'prenom')
                ],
                'empty_message': 'No students linked.',
            }
        ],
        topbar_context='2. Students / Universities',
    )


def ui_universites_edit(request, id_universite):
    u = get_object_or_404(Universite, pk=id_universite)
    return _render_edit(
        request,
        instance=u,
        page_title=f'Modifier : {u.nom}',
        field_specs=_universite_field_specs(),
        success_url=reverse('accommodation:ui_universites_detail', args=[u.id_universite]),
        cancel_url=reverse('accommodation:ui_universites_detail', args=[u.id_universite]),
        conflict_message='A university with this name already exists.',
    )


def ui_universites_delete(request, id_universite):
    u = get_object_or_404(Universite, pk=id_universite)
    return _render_delete(
        request,
        instance=u,
        page_title=f"Supprimer l'université : {u.nom}",
        object_label=u.nom,
        cancel_url=reverse('accommodation:ui_universites_detail', args=[u.id_universite]),
        success_url=reverse('accommodation:ui_universites_list'),
    )


def _etudiant_field_specs():
    return [
        {'name': 'universite', 'label': 'University', 'type': 'fk', 'model': Universite, 'required': False, 'options': _fk_options(Universite.objects.order_by('nom'))},
        {'name': 'numero_etudiant', 'label': 'Number étudiant', 'type': 'text', 'required': True},
        {'name': 'nom', 'label': 'Name', 'type': 'text', 'required': True},
        {'name': 'prenom', 'label': 'First Name', 'type': 'text', 'required': True},
        {'name': 'email', 'label': 'Email', 'type': 'email', 'required': True},
        {'name': 'telephone', 'label': 'Phone', 'type': 'text', 'required': True},
        {'name': 'adresse', 'label': 'Address', 'type': 'text', 'required': True, 'full_width': True},
        {'name': 'formation', 'label': 'Program', 'type': 'text', 'required': True},
        {'name': 'niveau_etude', 'label': "Study Level", 'type': 'text', 'required': True},
        {'name': 'date_debut_formation', 'label': 'Start de formation', 'type': 'date', 'required': True},
    ]


def ui_etudiants_list(request):
    qs = Etudiant.objects.select_related('universite').order_by('nom', 'prenom')
    q = request.GET.get('q', '').strip()
    univ_id = request.GET.get('universite', '').strip()
    if q:
        qs = qs.filter(Q(nom__icontains=q) | Q(prenom__icontains=q) | Q(email__icontains=q) | Q(numero_etudiant__icontains=q))
    if univ_id.isdigit():
        qs = qs.filter(universite_id=int(univ_id))
    rows = []
    for e in qs:
        detail_url = reverse('accommodation:ui_etudiants_detail', args=[e.id_etudiant])
        rows.append({
            'cells': [
                {'value': f'{e.prenom} {e.nom}', 'is_primary': True, 'url': detail_url},
                {'value': e.numero_etudiant},
                {'value': e.universite.nom if e.universite else '—'},
                {'value': e.email},
                {'value': e.formation},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_etudiants_edit', args=[e.id_etudiant]),
            'delete_url': reverse('accommodation:ui_etudiants_delete', args=[e.id_etudiant]),
        })
    return _render_list(
        request,
        page_title='Students',
        page_subtitle='Student records, programs, and university links.',
        columns=['Student', 'Number', 'University', 'Email', 'Program'],
        rows=rows,
        create_url=reverse('accommodation:ui_etudiants_create'),
        create_label='New Student',
        search_query=q,
        search_placeholder='Search by name, email, number...',
        filters=[{'name': 'universite', 'label': 'University', 'value': univ_id, 'options': _fk_options(Universite.objects.order_by('nom'))}],
        empty_message='No students recorded.',
        topbar_context='2. Students / Étudiants',
    )


def ui_etudiants_create(request):
    specs = _apply_get_defaults(_etudiant_field_specs(), request, {'universite': 'universite'})
    return _render_create(
        request,
        page_title='New Student',
        field_specs=specs,
        create_fn=lambda d: creer_etudiant(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_etudiants_detail', args=[o.id_etudiant]),
        cancel_url=reverse('accommodation:ui_etudiants_list'),
        success_message='Student created successfully.',
    )


def ui_etudiants_detail(request, id_etudiant):
    e = get_object_or_404(Etudiant.objects.select_related('universite'), pk=id_etudiant)
    return _render_detail(
        request,
        page_title=f'{e.prenom} {e.nom}',
        page_subtitle=f'{e.numero_etudiant} — {e.formation}',
        back_url=reverse('accommodation:ui_etudiants_list'),
        back_label='Back to Students',
        edit_url=reverse('accommodation:ui_etudiants_edit', args=[e.id_etudiant]),
        delete_url=reverse('accommodation:ui_etudiants_delete', args=[e.id_etudiant]),
        template_name='accommodation/bloc2/etudiant_detail.html',
        extra_context={'etudiant': e},
        fields=[
            {'label': 'Number étudiant', 'value': e.numero_etudiant},
            {'label': 'University', 'value': e.universite.nom if e.universite else '—', 'url': reverse('accommodation:ui_universites_detail', args=[e.universite_id]) if e.universite_id else ''},
            {'label': 'Email', 'value': e.email},
            {'label': 'Phone', 'value': e.telephone},
            {'label': 'Address', 'value': e.adresse, 'is_long': True},
            {'label': 'Program', 'value': e.formation},
            {'label': 'Niveau', 'value': e.niveau_etude},
            {'label': 'Start formation', 'value': serialize_date(e.date_debut_formation)},
        ],
        related_sections=[
            {
                'title': "Emergency Contacts",
                'columns': ['Name', 'Relation', 'Phone'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_contacts_urgence_create')}?etudiant={e.id_etudiant}",
                'create_label': 'Add',
                'rows': [{'cells': [{'value': f'{c.prenom} {c.nom}'}, {'value': c.relation}, {'value': c.telephone}], 'detail_url': reverse('accommodation:ui_contacts_urgence_detail', args=[c.id_contact])} for c in e.contacts_urgence.order_by('id_contact')],
                'empty_message': "No emergency contacts.",
            },
            {
                'title': 'Applications',
                'columns': ['ID', 'Check-in', 'Budget', 'Status'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_candidatures_create')}?etudiant={e.id_etudiant}",
                'create_label': 'New',
                'rows': [{'cells': [{'value': f'#{c.id_candidature}'}, {'value': serialize_date(c.date_arrivee)}, {'value': f'{c.budget} £'}, {'value': c.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(c.statut)}], 'detail_url': reverse('accommodation:ui_candidatures_detail', args=[c.id_candidature])} for c in e.candidatures.order_by('-date_soumission')],
                'empty_message': 'No applications.',
            },
            {
                'title': 'Verifications de location',
                'columns': ['Date', 'Method', 'Result'],
                'has_actions': True,
                'rows': [{'cells': [{'value': serialize_date(v.date_verification)}, {'value': v.methode}, {'value': v.resultat}], 'detail_url': reverse('accommodation:ui_verifications_location_detail', args=[v.id_verification])} for v in e.verifications_location.order_by('-date_verification')],
                'empty_message': 'No verifications recorded.',
            },
            {
                'title': 'Occupied Contracts',
                'columns': ['Contract', 'Rent', 'Billing Period', 'Status'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'Contrat #{ct.id_contrat}'}, {'value': f'{ct.loyer} £'}, {'value': ct.get_periodicite_display()}, {'value': ct.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(ct.statut)}], 'detail_url': reverse('accommodation:ui_contrats_detail', args=[ct.id_contrat])} for ct in e.contrats.order_by('-id_contrat')],
                'empty_message': 'No linked contracts.',
            },
            {
                'title': 'Maintenance Requests',
                'columns': ['ID', 'Urgency', 'Status', 'Description'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'#{d.id_demande}'}, {'value': d.get_urgence_display(), 'is_badge': True, 'badge_class': _badge_class(d.urgence)}, {'value': d.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(d.statut)}, {'value': d.description}], 'detail_url': reverse('accommodation:ui_demandes_maintenance_detail', args=[d.id_demande])} for d in e.demandes_maintenance.order_by('-date_creation')],
                'empty_message': 'No maintenance requests.',
            },
            {
                'title': 'Complaints',
                'columns': ['ID', 'Subject', 'Status'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'#{r.id_reclamation}'}, {'value': r.objet}, {'value': r.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(r.statut)}], 'detail_url': reverse('accommodation:ui_reclamations_detail', args=[r.id_reclamation])} for r in e.reclamations.order_by('-date_creation')],
                'empty_message': 'No complaints.',
            },
        ],
        topbar_context='2. Students / Étudiants',
    )


def ui_etudiants_edit(request, id_etudiant):
    e = get_object_or_404(Etudiant, pk=id_etudiant)
    return _render_edit(
        request,
        instance=e,
        page_title=f'Modifier : {e.prenom} {e.nom}',
        field_specs=_etudiant_field_specs(),
        success_url=reverse('accommodation:ui_etudiants_detail', args=[e.id_etudiant]),
        cancel_url=reverse('accommodation:ui_etudiants_detail', args=[e.id_etudiant]),
        conflict_message='A student with this email or student number already exists.',
    )


def ui_etudiants_delete(request, id_etudiant):
    e = get_object_or_404(Etudiant, pk=id_etudiant)
    return _render_delete(
        request,
        instance=e,
        page_title=f"Supprimer l'étudiant : {e.prenom} {e.nom}",
        object_label=str(e),
        cancel_url=reverse('accommodation:ui_etudiants_detail', args=[e.id_etudiant]),
        success_url=reverse('accommodation:ui_etudiants_list'),
    )


def _contact_field_specs():
    return [
        {'name': 'etudiant', 'label': 'Student', 'type': 'fk', 'model': Etudiant, 'required': True, 'options': _fk_options(Etudiant.objects.order_by('nom', 'prenom'))},
        {'name': 'nom', 'label': 'Name', 'type': 'text', 'required': True},
        {'name': 'prenom', 'label': 'First Name', 'type': 'text', 'required': True},
        {'name': 'telephone', 'label': 'Phone', 'type': 'text', 'required': True},
        {'name': 'relation', 'label': 'Relation', 'type': 'text', 'required': True},
    ]


def ui_contacts_urgence_list(request):
    qs = ContactUrgence.objects.select_related('etudiant').order_by('id_contact')
    etudiant_id = request.GET.get('etudiant', '').strip()
    if etudiant_id.isdigit():
        qs = qs.filter(etudiant_id=int(etudiant_id))
    rows = []
    for c in qs:
        detail_url = reverse('accommodation:ui_contacts_urgence_detail', args=[c.id_contact])
        rows.append({
            'cells': [{'value': f'{c.prenom} {c.nom}', 'is_primary': True, 'url': detail_url}, {'value': str(c.etudiant)}, {'value': c.relation}, {'value': c.telephone}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_contacts_urgence_edit', args=[c.id_contact]),
            'delete_url': reverse('accommodation:ui_contacts_urgence_delete', args=[c.id_contact]),
        })
    return _render_list(
        request,
        page_title="Emergency Contacts",
        columns=['Contact', 'Student', 'Relation', 'Phone'],
        rows=rows,
        create_url=reverse('accommodation:ui_contacts_urgence_create'),
        create_label='New Contact',
        filters=[{'name': 'etudiant', 'label': 'Student', 'value': etudiant_id, 'options': _fk_options(Etudiant.objects.order_by('nom', 'prenom'))}],
        empty_message="No emergency contacts.",
        topbar_context="2. Students / Emergency Contacts",
    )


def ui_contacts_urgence_create(request):
    specs = _apply_get_defaults(_contact_field_specs(), request, {'etudiant': 'etudiant'})
    return _render_create(
        request,
        page_title="New Emergency Contact",
        field_specs=specs,
        create_fn=lambda d: creer_contact_urgence(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_contacts_urgence_detail', args=[o.id_contact]),
        cancel_url=reverse('accommodation:ui_contacts_urgence_list'),
        success_message="Emergency contact created.",
    )


def ui_contacts_urgence_detail(request, id_contact):
    c = get_object_or_404(ContactUrgence.objects.select_related('etudiant'), pk=id_contact)
    return _render_detail(
        request,
        page_title=f'{c.prenom} {c.nom}',
        back_url=reverse('accommodation:ui_contacts_urgence_list'),
        edit_url=reverse('accommodation:ui_contacts_urgence_edit', args=[c.id_contact]),
        delete_url=reverse('accommodation:ui_contacts_urgence_delete', args=[c.id_contact]),
        fields=[
            {'label': 'Student', 'value': str(c.etudiant), 'url': reverse('accommodation:ui_etudiants_detail', args=[c.etudiant_id])},
            {'label': 'Name', 'value': c.nom},
            {'label': 'First Name', 'value': c.prenom},
            {'label': 'Relation', 'value': c.relation},
            {'label': 'Phone', 'value': c.telephone},
        ],
        topbar_context="2. Students / Emergency Contacts",
    )


def ui_contacts_urgence_edit(request, id_contact):
    c = get_object_or_404(ContactUrgence, pk=id_contact)
    return _render_edit(
        request,
        instance=c,
        page_title=f'Modifier : {c.prenom} {c.nom}',
        field_specs=_contact_field_specs(),
        success_url=reverse('accommodation:ui_contacts_urgence_detail', args=[c.id_contact]),
        cancel_url=reverse('accommodation:ui_contacts_urgence_detail', args=[c.id_contact]),
    )


def ui_contacts_urgence_delete(request, id_contact):
    c = get_object_or_404(ContactUrgence, pk=id_contact)
    return _render_delete(
        request,
        instance=c,
        page_title=f'Supprimer : {c.prenom} {c.nom}',
        object_label=str(c),
        cancel_url=reverse('accommodation:ui_contacts_urgence_detail', args=[c.id_contact]),
        success_url=reverse('accommodation:ui_contacts_urgence_list'),
    )


def _garant_field_specs():
    return [
        {'name': 'nom', 'label': 'Name', 'type': 'text', 'required': True},
        {'name': 'prenom', 'label': 'First Name', 'type': 'text', 'required': True},
        {'name': 'relation', 'label': 'Relation', 'type': 'text', 'required': True},
        {'name': 'email', 'label': 'Email', 'type': 'email', 'required': True},
        {'name': 'telephone', 'label': 'Phone', 'type': 'text', 'required': True},
        {'name': 'statut_verification', 'label': 'Verification Status', 'type': 'select', 'required': True, 'default': 'en_attente', 'options': Garant.STATUT_CHOICES},
        {'name': 'adresse', 'label': 'Address', 'type': 'text', 'required': True, 'full_width': True},
    ]


def ui_garants_list(request):
    qs = Garant.objects.order_by('nom', 'prenom')
    q = request.GET.get('q', '').strip()
    statut = request.GET.get('statut', '').strip()
    if q:
        qs = qs.filter(Q(nom__icontains=q) | Q(prenom__icontains=q) | Q(email__icontains=q))
    if statut:
        qs = qs.filter(statut_verification=statut)
    rows = []
    for g in qs:
        detail_url = reverse('accommodation:ui_garants_detail', args=[g.id_garant])
        rows.append({
            'cells': [
                {'value': f'{g.prenom} {g.nom}', 'is_primary': True, 'url': detail_url},
                {'value': g.relation},
                {'value': g.email},
                {'value': g.get_statut_verification_display(), 'is_badge': True, 'badge_class': _badge_class(g.statut_verification)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_garants_edit', args=[g.id_garant]),
            'delete_url': reverse('accommodation:ui_garants_delete', args=[g.id_garant]),
        })
    return _render_list(
        request,
        page_title='Guarantors',
        columns=['Guarantor', 'Relation', 'Email', 'Verification'],
        rows=rows,
        create_url=reverse('accommodation:ui_garants_create'),
        create_label='New Guarantor',
        search_query=q,
        search_placeholder='Rechercher par nom ou email...',
        filters=[{'name': 'statut', 'label': 'Verification', 'value': statut, 'options': Garant.STATUT_CHOICES}],
        empty_message='No guarantors recorded.',
        topbar_context='2. Students / Garants',
    )


def ui_garants_create(request):
    return _render_create(
        request,
        page_title='New Guarantor',
        field_specs=_garant_field_specs(),
        create_fn=lambda d: creer_garant(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_garants_detail', args=[o.id_garant]),
        cancel_url=reverse('accommodation:ui_garants_list'),
        success_message='Guarantor created successfully.',
    )


def ui_garants_detail(request, id_garant):
    g = get_object_or_404(Garant, pk=id_garant)
    return _render_detail(
        request,
        page_title=f'{g.prenom} {g.nom}',
        status_label=g.get_statut_verification_display(),
        status_badge_class=_badge_class(g.statut_verification),
        back_url=reverse('accommodation:ui_garants_list'),
        edit_url=reverse('accommodation:ui_garants_edit', args=[g.id_garant]),
        delete_url=reverse('accommodation:ui_garants_delete', args=[g.id_garant]),
        fields=[
            {'label': 'Name', 'value': g.nom},
            {'label': 'First Name', 'value': g.prenom},
            {'label': 'Relation', 'value': g.relation},
            {'label': 'Email', 'value': g.email},
            {'label': 'Phone', 'value': g.telephone},
            {'label': 'Address', 'value': g.adresse, 'is_long': True},
            {'label': 'Verification', 'value': g.get_statut_verification_display(), 'is_badge': True, 'badge_class': _badge_class(g.statut_verification)},
        ],
        topbar_context='2. Students / Garants',
    )


def ui_garants_edit(request, id_garant):
    g = get_object_or_404(Garant, pk=id_garant)
    return _render_edit(
        request,
        instance=g,
        page_title=f'Modifier : {g.prenom} {g.nom}',
        field_specs=_garant_field_specs(),
        success_url=reverse('accommodation:ui_garants_detail', args=[g.id_garant]),
        cancel_url=reverse('accommodation:ui_garants_detail', args=[g.id_garant]),
    )


def ui_garants_delete(request, id_garant):
    g = get_object_or_404(Garant, pk=id_garant)
    return _render_delete(
        request,
        instance=g,
        page_title=f'Supprimer : {g.prenom} {g.nom}',
        object_label=str(g),
        cancel_url=reverse('accommodation:ui_garants_detail', args=[g.id_garant]),
        success_url=reverse('accommodation:ui_garants_list'),
    )


def _candidature_field_specs():
    return [
        {'name': 'etudiant', 'label': 'Student', 'type': 'fk', 'model': Etudiant, 'required': True, 'options': _fk_options(Etudiant.objects.order_by('nom', 'prenom'))},
        {'name': 'date_soumission', 'label': 'Submission Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'date_arrivee', 'label': "Desired Check-in Date", 'type': 'date', 'required': True},
        {'name': 'duree_souhaitee', 'label': 'Desired Duration (months)', 'type': 'number', 'number_mode': 'positive', 'required': True},
        {'name': 'budget', 'label': 'Budget (£)', 'type': 'decimal', 'required': True},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'soumise', 'options': Candidature.STATUT_CHOICES},
        {'name': 'date_decision', 'label': 'Decision Date', 'type': 'date', 'required': False},
        {'name': 'garants', 'label': 'Guarantors', 'type': 'multiselect', 'model': Garant, 'required': False, 'full_width': True, 'options': _fk_options(Garant.objects.order_by('nom', 'prenom'))},
        {'name': 'motif_refus', 'label': 'Reason de refus', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_candidatures_list(request):
    qs = Candidature.objects.select_related('etudiant').order_by('-date_soumission', '-id_candidature')
    statut = request.GET.get('statut', '').strip()
    etudiant_id = request.GET.get('etudiant', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    if etudiant_id.isdigit():
        qs = qs.filter(etudiant_id=int(etudiant_id))
    rows = []
    for c in qs:
        detail_url = reverse('accommodation:ui_candidatures_detail', args=[c.id_candidature])
        rows.append({
            'cells': [
                {'value': f'#{c.id_candidature}', 'is_primary': True, 'url': detail_url},
                {'value': str(c.etudiant)},
                {'value': serialize_date(c.date_arrivee)},
                {'value': f'{c.budget} £'},
                {'value': c.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(c.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_candidatures_edit', args=[c.id_candidature]),
            'delete_url': reverse('accommodation:ui_candidatures_delete', args=[c.id_candidature]),
        })
    return _render_list(
        request,
        page_title='Applications',
        page_subtitle='Track student housing applications.',
        columns=['ID', 'Student', 'Check-in', 'Budget', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_candidatures_create'),
        create_label='New Application',
        filters=[
            {'name': 'statut', 'label': 'Status', 'value': statut, 'options': Candidature.STATUT_CHOICES},
            {'name': 'etudiant', 'label': 'Student', 'value': etudiant_id, 'options': _fk_options(Etudiant.objects.order_by('nom', 'prenom'))},
        ],
        empty_message='No applications recorded.',
        topbar_context='2. Students / Candidatures',
    )


def ui_candidatures_create(request):
    specs = _apply_get_defaults(_candidature_field_specs(), request, {'etudiant': 'etudiant'})
    return _render_create(
        request,
        page_title='New Application',
        field_specs=specs,
        create_fn=lambda d: creer_candidature(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_candidatures_detail', args=[o.id_candidature]),
        cancel_url=reverse('accommodation:ui_candidatures_list'),
        success_message='Application created successfully.',
    )


def ui_candidatures_detail(request, id_candidature):
    c = get_object_or_404(Candidature.objects.select_related('etudiant'), pk=id_candidature)
    preferences = c.preferences.select_related('type_logement').order_by('rang', 'id_preference')
    documents = c.documents.order_by('-date_upload', 'id_document')
    offres = c.offres.select_related('unite_logement').order_by('-date_offre', '-id_offre')
    garants = c.garants.order_by('nom', 'prenom')
    return _render_detail(
        request,
        page_title=f'Candidature #{c.id_candidature}',
        page_subtitle=str(c.etudiant),
        status_label=c.get_statut_display(),
        status_badge_class=_badge_class(c.statut),
        back_url=reverse('accommodation:ui_candidatures_list'),
        back_label='Back to Applications',
        edit_url=reverse('accommodation:ui_candidatures_edit', args=[c.id_candidature]),
        delete_url=reverse('accommodation:ui_candidatures_delete', args=[c.id_candidature]),
        template_name='accommodation/bloc2/candidature_detail.html',
        extra_context={'candidature': c, 'statut_choices': Candidature.STATUT_CHOICES, 'documents': documents},
        fields=[
            {'label': 'Student', 'value': str(c.etudiant), 'url': reverse('accommodation:ui_etudiants_detail', args=[c.etudiant_id])},
            {'label': 'Submission', 'value': serialize_date(c.date_soumission)},
            {'label': 'Desired Check-in', 'value': serialize_date(c.date_arrivee)},
            {'label': 'Desired Duration', 'value': f'{c.duree_souhaitee} mois'},
            {'label': 'Budget', 'value': f'{c.budget} £'},
            {'label': 'Decision', 'value': serialize_date(c.date_decision) or '—'},
            {'label': 'Status', 'value': c.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(c.statut)},
            {'label': 'Reason de refus', 'value': c.motif_refus, 'is_long': True},
        ],
        related_sections=[
            {
                'title': 'Preferences (ordered by rank)',
                'columns': ['Rank', 'Borough', 'Type', 'Max Budget'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_preferences_create')}?candidature={c.id_candidature}",
                'create_label': 'Add',
                'rows': [{'cells': [{'value': p.rang}, {'value': p.borough_souhaite}, {'value': p.type_logement.libelle if p.type_logement else '—'}, {'value': f'{p.budget_max} £'}], 'detail_url': reverse('accommodation:ui_preferences_detail', args=[p.id_preference])} for p in preferences],
                'empty_message': 'No preferences recorded.',
            },
            {
                'title': 'Guarantors',
                'columns': ['Name', 'Relation', 'Status'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'{g.prenom} {g.nom}'}, {'value': g.relation}, {'value': g.get_statut_verification_display(), 'is_badge': True, 'badge_class': _badge_class(g.statut_verification)}], 'detail_url': reverse('accommodation:ui_garants_detail', args=[g.id_garant])} for g in garants],
                'empty_message': 'No linked guarantors.',
            },
            {
                'title': 'Issued Offers',
                'columns': ['Offer', 'Unit', 'Expiration', 'Amount', 'Status'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_offres_create')}?candidature={c.id_candidature}",
                'create_label': 'Issue Offer',
                'rows': [{'cells': [{'value': f'#{o.id_offre}'}, {'value': str(o.unite_logement)}, {'value': serialize_date(o.date_expiration)}, {'value': f'{o.montant_estime} £'}, {'value': o.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(o.statut)}], 'detail_url': reverse('accommodation:ui_offres_detail', args=[o.id_offre])} for o in offres],
                'empty_message': 'No offers issued.',
            },
        ],
        topbar_context='2. Students / Candidatures',
    )


def ui_candidatures_statut(request, id_candidature):
    c = get_object_or_404(Candidature, pk=id_candidature)
    if request.method == 'POST':
        nouveau_statut = request.POST.get('statut', '').strip()
        updates = {'statut': nouveau_statut, 'motif_refus': request.POST.get('motif_refus', '').strip()}
        if nouveau_statut in ('acceptee', 'refusee'):
            updates['date_decision'] = timezone.localdate()
        try:
            modifier_instance(c, updates)
            messages.success(request, 'Application status updated.')
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_candidatures_detail', id_candidature=c.id_candidature)


def ui_candidatures_edit(request, id_candidature):
    c = get_object_or_404(Candidature, pk=id_candidature)
    return _render_edit(
        request,
        instance=c,
        page_title=f'Modifier : Candidature #{c.id_candidature}',
        field_specs=_candidature_field_specs(),
        success_url=reverse('accommodation:ui_candidatures_detail', args=[c.id_candidature]),
        cancel_url=reverse('accommodation:ui_candidatures_detail', args=[c.id_candidature]),
    )


def ui_candidatures_delete(request, id_candidature):
    c = get_object_or_404(Candidature, pk=id_candidature)
    return _render_delete(
        request,
        instance=c,
        page_title=f'Supprimer : Candidature #{c.id_candidature}',
        object_label=str(c),
        cancel_url=reverse('accommodation:ui_candidatures_detail', args=[c.id_candidature]),
        success_url=reverse('accommodation:ui_candidatures_list'),
    )


def _preference_field_specs():
    return [
        {'name': 'candidature', 'label': 'Application', 'type': 'fk', 'model': Candidature, 'required': True, 'options': _fk_options(Candidature.objects.order_by('-id_candidature'))},
        {'name': 'type_logement', 'label': 'Preferred Type', 'type': 'fk', 'model': TypeLogement, 'required': False, 'options': _fk_options(TypeLogement.objects.order_by('libelle'))},
        {'name': 'rang', 'label': 'Rank', 'type': 'number', 'number_mode': 'positive', 'required': True, 'default': '1'},
        {'name': 'borough_souhaite', 'label': 'Preferred Borough', 'type': 'text', 'required': True},
        {'name': 'budget_max', 'label': 'Max Budget (£)', 'type': 'decimal', 'required': True},
    ]


def ui_preferences_list(request):
    qs = Preference.objects.select_related('candidature', 'type_logement').order_by('candidature_id', 'rang', 'id_preference')
    cand_id = request.GET.get('candidature', '').strip()
    if cand_id.isdigit():
        qs = qs.filter(candidature_id=int(cand_id))
    rows = []
    for p in qs:
        detail_url = reverse('accommodation:ui_preferences_detail', args=[p.id_preference])
        rows.append({
            'cells': [
                {'value': f'Candidature #{p.candidature_id}', 'is_primary': True, 'url': detail_url},
                {'value': p.rang},
                {'value': p.borough_souhaite},
                {'value': p.type_logement.libelle if p.type_logement else '—'},
                {'value': f'{p.budget_max} £'},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_preferences_edit', args=[p.id_preference]),
            'delete_url': reverse('accommodation:ui_preferences_delete', args=[p.id_preference]),
        })
    return _render_list(
        request,
        page_title='Preferences',
        columns=['Application', 'Rank', 'Borough', 'Type', 'Max Budget'],
        rows=rows,
        create_url=reverse('accommodation:ui_preferences_create'),
        create_label='New Preference',
        filters=[{'name': 'candidature', 'label': 'Application', 'value': cand_id, 'options': _fk_options(Candidature.objects.order_by('-id_candidature'))}],
        empty_message='No preferences recorded.',
        topbar_context='2. Students / Preferences',
    )


def ui_preferences_create(request):
    specs = _apply_get_defaults(_preference_field_specs(), request, {'candidature': 'candidature'})
    return _render_create(
        request,
        page_title='New Preference',
        field_specs=specs,
        create_fn=lambda d: ajouter_preference(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_candidatures_detail', args=[o.candidature_id]),
        cancel_url=reverse('accommodation:ui_preferences_list'),
        success_message='Preference added.',
    )


def ui_preferences_detail(request, id_preference):
    p = get_object_or_404(Preference.objects.select_related('candidature', 'type_logement'), pk=id_preference)
    return _render_detail(
        request,
        page_title=f'Préférence #{p.id_preference}',
        back_url=reverse('accommodation:ui_preferences_list'),
        edit_url=reverse('accommodation:ui_preferences_edit', args=[p.id_preference]),
        delete_url=reverse('accommodation:ui_preferences_delete', args=[p.id_preference]),
        fields=[
            {'label': 'Application', 'value': f'#{p.candidature_id}', 'url': reverse('accommodation:ui_candidatures_detail', args=[p.candidature_id])},
            {'label': 'Rank', 'value': p.rang},
            {'label': 'Preferred Borough', 'value': p.borough_souhaite},
            {'label': 'Preferred Type', 'value': p.type_logement.libelle if p.type_logement else '—'},
            {'label': 'Max Budget', 'value': f'{p.budget_max} £'},
        ],
        topbar_context='2. Students / Preferences',
    )


def ui_preferences_edit(request, id_preference):
    p = get_object_or_404(Preference, pk=id_preference)
    return _render_edit(
        request,
        instance=p,
        page_title=f'Modifier : Préférence #{p.id_preference}',
        field_specs=_preference_field_specs(),
        success_url=reverse('accommodation:ui_preferences_detail', args=[p.id_preference]),
        cancel_url=reverse('accommodation:ui_preferences_detail', args=[p.id_preference]),
        conflict_message='A preference already exists for this rank on this application.',
    )


def ui_preferences_delete(request, id_preference):
    p = get_object_or_404(Preference, pk=id_preference)
    return _render_delete(
        request,
        instance=p,
        page_title=f'Supprimer : Préférence #{p.id_preference}',
        object_label=str(p),
        cancel_url=reverse('accommodation:ui_preferences_detail', args=[p.id_preference]),
        success_url=reverse('accommodation:ui_preferences_list'),
    )


def _document_field_specs():
    return [
        {'name': 'candidature', 'label': 'Application', 'type': 'fk', 'model': Candidature, 'required': True, 'options': _fk_options(Candidature.objects.order_by('-id_candidature'))},
        {'name': 'type_document', 'label': 'Document Type', 'type': 'text', 'required': True, 'placeholder': 'Ex. Passeport'},
        {'name': 'chemin_fichier', 'label': 'File Path', 'type': 'text', 'required': True, 'full_width': True},
        {'name': 'statut_verification', 'label': 'Verification Status', 'type': 'select', 'required': True, 'default': 'en_attente', 'options': Document.STATUT_CHOICES},
    ]


def ui_documents_list(request):
    qs = Document.objects.select_related('candidature').order_by('-date_upload', '-id_document')
    statut = request.GET.get('statut', '').strip()
    cand_id = request.GET.get('candidature', '').strip()
    if statut:
        qs = qs.filter(statut_verification=statut)
    if cand_id.isdigit():
        qs = qs.filter(candidature_id=int(cand_id))
    rows = []
    for d in qs:
        detail_url = reverse('accommodation:ui_documents_detail', args=[d.id_document])
        rows.append({
            'cells': [
                {'value': d.type_document, 'is_primary': True, 'url': detail_url},
                {'value': f'Candidature #{d.candidature_id}'},
                {'value': d.chemin_fichier},
                {'value': d.get_statut_verification_display(), 'is_badge': True, 'badge_class': _badge_class(d.statut_verification)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_documents_edit', args=[d.id_document]),
            'delete_url': reverse('accommodation:ui_documents_delete', args=[d.id_document]),
        })
    return _render_list(
        request,
        page_title='Documents',
        columns=['Type', 'Application', 'Fichier', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_documents_create'),
        create_label='New Document',
        filters=[
            {'name': 'statut', 'label': 'Verification', 'value': statut, 'options': Document.STATUT_CHOICES},
            {'name': 'candidature', 'label': 'Application', 'value': cand_id, 'options': _fk_options(Candidature.objects.order_by('-id_candidature'))},
        ],
        empty_message='No documents recorded.',
        topbar_context='2. Students / Documents',
    )


def ui_documents_create(request):
    specs = _apply_get_defaults(_document_field_specs(), request, {'candidature': 'candidature'})
    return _render_create(
        request,
        page_title='New Document',
        field_specs=specs,
        create_fn=lambda d: creer_document(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_documents_detail', args=[o.id_document]),
        cancel_url=reverse('accommodation:ui_documents_list'),
        success_message='Document added.',
    )


def ui_documents_detail(request, id_document):
    d = get_object_or_404(Document.objects.select_related('candidature'), pk=id_document)
    return _render_detail(
        request,
        page_title=f'{d.type_document} (#{d.id_document})',
        status_label=d.get_statut_verification_display(),
        status_badge_class=_badge_class(d.statut_verification),
        back_url=reverse('accommodation:ui_documents_list'),
        edit_url=reverse('accommodation:ui_documents_edit', args=[d.id_document]),
        delete_url=reverse('accommodation:ui_documents_delete', args=[d.id_document]),
        fields=[
            {'label': 'Application', 'value': f'#{d.candidature_id}', 'url': reverse('accommodation:ui_candidatures_detail', args=[d.candidature_id])},
            {'label': 'Type', 'value': d.type_document},
            {'label': 'Chemin', 'value': d.chemin_fichier, 'is_long': True},
            {'label': 'Upload Date', 'value': serialize_datetime(d.date_upload)},
            {'label': 'Verification Status', 'value': d.get_statut_verification_display(), 'is_badge': True, 'badge_class': _badge_class(d.statut_verification)},
        ],
        topbar_context='2. Students / Documents',
    )


def ui_documents_verifier(request, id_document):
    d = get_object_or_404(Document, pk=id_document)
    next_url = request.POST.get('next', '').strip()
    if request.method == 'POST':
        try:
            modifier_instance(d, {'statut_verification': request.POST.get('statut_verification', '').strip()})
            messages.success(request, 'Document verification status updated.')
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect('accommodation:ui_documents_detail', id_document=d.id_document)


def ui_documents_edit(request, id_document):
    d = get_object_or_404(Document, pk=id_document)
    return _render_edit(
        request,
        instance=d,
        page_title=f'Modifier : Document #{d.id_document}',
        field_specs=_document_field_specs(),
        success_url=reverse('accommodation:ui_documents_detail', args=[d.id_document]),
        cancel_url=reverse('accommodation:ui_documents_detail', args=[d.id_document]),
    )


def ui_documents_delete(request, id_document):
    d = get_object_or_404(Document, pk=id_document)
    return _render_delete(
        request,
        instance=d,
        page_title=f'Supprimer : Document #{d.id_document}',
        object_label=str(d),
        cancel_url=reverse('accommodation:ui_documents_detail', args=[d.id_document]),
        success_url=reverse('accommodation:ui_documents_list'),
    )


def _offre_field_specs(include_statut=False):
    specs = [
        {'name': 'candidature', 'label': 'Application', 'type': 'fk', 'model': Candidature, 'required': True, 'options': _fk_options(Candidature.objects.order_by('-id_candidature'))},
        {'name': 'unite_logement', 'label': 'Housing Unit', 'type': 'fk', 'model': UniteLogement, 'required': True, 'options': _fk_options(UniteLogement.objects.order_by('numero'))},
        {'name': 'date_offre', 'label': "Offer Date", 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'date_expiration', 'label': "Expiration Date", 'type': 'date', 'required': True},
        {'name': 'montant_estime', 'label': 'Estimated Amount (£)', 'type': 'decimal', 'required': True},
    ]
    if include_statut:
        specs.append({'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'options': Offre.STATUT_CHOICES})
    return specs


def ui_offres_list(request):
    qs = Offre.objects.select_related('candidature', 'unite_logement').order_by('-date_offre', '-id_offre')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for o in qs:
        detail_url = reverse('accommodation:ui_offres_detail', args=[o.id_offre])
        rows.append({
            'cells': [
                {'value': f'Offre #{o.id_offre}', 'is_primary': True, 'url': detail_url},
                {'value': f'Candidature #{o.candidature_id}'},
                {'value': str(o.unite_logement)},
                {'value': f'{o.montant_estime} £'},
                {'value': serialize_date(o.date_expiration)},
                {'value': o.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(o.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_offres_edit', args=[o.id_offre]),
            'delete_url': reverse('accommodation:ui_offres_delete', args=[o.id_offre]),
        })
    return _render_list(
        request,
        page_title='Offers',
        columns=['Offer', 'Application', 'Unit', 'Amount', 'Expiration', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_offres_create'),
        create_label='New Offer',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Offre.STATUT_CHOICES}],
        empty_message='No offers recorded.',
        topbar_context='3. Bookings & Finance / Offres',
    )


def ui_offres_create(request):
    specs = _apply_get_defaults(_offre_field_specs(), request, {'candidature': 'candidature', 'unite_logement': 'unite'})
    return _render_create(
        request,
        page_title='New Offer',
        field_specs=specs,
        create_fn=lambda d: creer_offre(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_offres_detail', args=[o.id_offre]),
        cancel_url=reverse('accommodation:ui_offres_list'),
        success_message='Offer issued successfully.',
    )


def ui_offres_detail(request, id_offre):
    o = get_object_or_404(Offre.objects.select_related('candidature', 'unite_logement'), pk=id_offre)
    reservation = Reservation.objects.filter(offre=o).first()
    return _render_detail(
        request,
        page_title=f'Offre #{o.id_offre}',
        status_label=o.get_statut_display(),
        status_badge_class=_badge_class(o.statut),
        back_url=reverse('accommodation:ui_offres_list'),
        edit_url=reverse('accommodation:ui_offres_edit', args=[o.id_offre]),
        delete_url=reverse('accommodation:ui_offres_delete', args=[o.id_offre]),
        template_name='accommodation/bloc3/offre_detail.html',
        extra_context={
            'offre': o,
            'offre_reservation': reservation,
            'default_date_arrivee': serialize_date(o.candidature.date_arrivee) or timezone.localdate().isoformat(),
            'default_date_depart': '',
        },
        fields=[
            {'label': 'Application', 'value': f'#{o.candidature_id}', 'url': reverse('accommodation:ui_candidatures_detail', args=[o.candidature_id])},
            {'label': 'Unit', 'value': str(o.unite_logement), 'url': reverse('accommodation:ui_unites_detail', args=[o.unite_logement_id])},
            {'label': "Offer Date", 'value': serialize_date(o.date_offre)},
            {'label': 'Expiration', 'value': serialize_date(o.date_expiration)},
            {'label': 'Estimated Amount', 'value': f'{o.montant_estime} £'},
            {'label': 'Status', 'value': o.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(o.statut)},
        ],
        topbar_context='3. Bookings & Finance / Offres',
    )


def ui_offres_accepter(request, id_offre):
    o = get_object_or_404(Offre, pk=id_offre)
    if request.method == 'POST':
        try:
            date_arrivee = parse_iso_date(request.POST.get('date_arrivee', ''), 'date_arrivee')
            date_depart = parse_iso_date(request.POST.get('date_depart', ''), 'date_depart')
            reservation = accepter_offre_et_reserver(o, date_arrivee, date_depart)
            messages.success(request, 'Offer accepted and reservation confirmed.')
            return redirect('accommodation:ui_reservations_detail', id_reservation=reservation.id_reservation)
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_offres_detail', id_offre=o.id_offre)


def ui_offres_edit(request, id_offre):
    o = get_object_or_404(Offre, pk=id_offre)
    return _render_edit(
        request,
        instance=o,
        page_title=f'Modifier : Offre #{o.id_offre}',
        field_specs=_offre_field_specs(include_statut=True),
        success_url=reverse('accommodation:ui_offres_detail', args=[o.id_offre]),
        cancel_url=reverse('accommodation:ui_offres_detail', args=[o.id_offre]),
    )


def ui_offres_delete(request, id_offre):
    o = get_object_or_404(Offre, pk=id_offre)
    return _render_delete(
        request,
        instance=o,
        page_title=f'Supprimer : Offre #{o.id_offre}',
        object_label=str(o),
        cancel_url=reverse('accommodation:ui_offres_detail', args=[o.id_offre]),
        success_url=reverse('accommodation:ui_offres_list'),
    )


def _reservation_field_specs():
    return [
        {'name': 'offre', 'label': 'Offer (optionnel)', 'type': 'fk', 'model': Offre, 'required': False, 'options': _fk_options(Offre.objects.order_by('-id_offre'))},
        {'name': 'unite_logement', 'label': 'Housing Unit', 'type': 'fk', 'model': UniteLogement, 'required': True, 'options': _fk_options(UniteLogement.objects.order_by('numero'))},
        {'name': 'date_reservation', 'label': 'Reservation Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'date_arrivee', 'label': "Check-in Date", 'type': 'date', 'required': True},
        {'name': 'date_depart', 'label': 'Check-out Date', 'type': 'date', 'required': True},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'en_attente', 'options': Reservation.STATUT_CHOICES},
    ]


def ui_reservations_list(request):
    qs = Reservation.objects.select_related('unite_logement', 'offre').order_by('-date_reservation', '-id_reservation')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for r in qs:
        detail_url = reverse('accommodation:ui_reservations_detail', args=[r.id_reservation])
        rows.append({
            'cells': [
                {'value': f'Réservation #{r.id_reservation}', 'is_primary': True, 'url': detail_url},
                {'value': str(r.unite_logement)},
                {'value': serialize_date(r.date_arrivee)},
                {'value': serialize_date(r.date_depart)},
                {'value': r.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(r.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_reservations_edit', args=[r.id_reservation]),
            'delete_url': reverse('accommodation:ui_reservations_delete', args=[r.id_reservation]),
        })
    return _render_list(
        request,
        page_title='Reservations',
        columns=['Reservation', 'Unit', 'Check-in', 'Check-out', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_reservations_create'),
        create_label='New Reservation',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Reservation.STATUT_CHOICES}],
        empty_message='No reservations recorded.',
        topbar_context='3. Bookings & Finance / Réservations',
    )


def ui_reservations_create(request):
    return _render_create(
        request,
        page_title='New Reservation',
        field_specs=_reservation_field_specs(),
        create_fn=lambda d: creer_reservation(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_reservations_detail', args=[o.id_reservation]),
        cancel_url=reverse('accommodation:ui_reservations_list'),
        success_message='Reservation created.',
    )


def ui_reservations_detail(request, id_reservation):
    r = get_object_or_404(Reservation.objects.select_related('unite_logement', 'offre'), pk=id_reservation)
    contrat = Contrat.objects.filter(reservation=r).first()
    return _render_detail(
        request,
        page_title=f'Réservation #{r.id_reservation}',
        status_label=r.get_statut_display(),
        status_badge_class=_badge_class(r.statut),
        back_url=reverse('accommodation:ui_reservations_list'),
        edit_url=reverse('accommodation:ui_reservations_edit', args=[r.id_reservation]),
        delete_url=reverse('accommodation:ui_reservations_delete', args=[r.id_reservation]),
        template_name='accommodation/bloc3/reservation_detail.html',
        extra_context={
            'reservation': r,
            'reservation_contrat': contrat,
            'periodicite_choices': Contrat.PERIODICITE_CHOICES,
            'default_loyer': r.offre.montant_estime if r.offre_id else '',
        },
        fields=[
            {'label': 'Unit', 'value': str(r.unite_logement), 'url': reverse('accommodation:ui_unites_detail', args=[r.unite_logement_id])},
            {'label': 'Offer', 'value': f'#{r.offre_id}' if r.offre_id else '—', 'url': reverse('accommodation:ui_offres_detail', args=[r.offre_id]) if r.offre_id else ''},
            {'label': 'Reservation Date', 'value': serialize_date(r.date_reservation)},
            {'label': 'Check-in', 'value': serialize_date(r.date_arrivee)},
            {'label': 'Check-out', 'value': serialize_date(r.date_depart)},
            {'label': 'Status', 'value': r.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(r.statut)},
        ],
        topbar_context='3. Bookings & Finance / Réservations',
    )


def ui_reservations_creer_contrat(request, id_reservation):
    r = get_object_or_404(Reservation, pk=id_reservation)
    if request.method == 'POST':
        try:
            loyer = parse_decimal(request.POST.get('loyer', ''), 'loyer')
            periodicite = request.POST.get('periodicite', 'mensuel').strip()
            contrat = creer_contrat_depuis_reservation(r, loyer=loyer, periodicite=periodicite)
            messages.success(request, 'Contract created from reservation.')
            return redirect('accommodation:ui_contrats_detail', id_contrat=contrat.id_contrat)
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_reservations_detail', id_reservation=r.id_reservation)


def ui_reservations_edit(request, id_reservation):
    r = get_object_or_404(Reservation, pk=id_reservation)
    return _render_edit(
        request,
        instance=r,
        page_title=f'Modifier : Réservation #{r.id_reservation}',
        field_specs=_reservation_field_specs(),
        success_url=reverse('accommodation:ui_reservations_detail', args=[r.id_reservation]),
        cancel_url=reverse('accommodation:ui_reservations_detail', args=[r.id_reservation]),
    )


def ui_reservations_delete(request, id_reservation):
    r = get_object_or_404(Reservation, pk=id_reservation)
    return _render_delete(
        request,
        instance=r,
        page_title=f'Supprimer : Réservation #{r.id_reservation}',
        object_label=str(r),
        cancel_url=reverse('accommodation:ui_reservations_detail', args=[r.id_reservation]),
        success_url=reverse('accommodation:ui_reservations_list'),
    )


def _contrat_field_specs():
    return [
        {'name': 'reservation', 'label': 'Reservation (confirmée)', 'type': 'fk', 'model': Reservation, 'required': False, 'options': _fk_options(Reservation.objects.order_by('-id_reservation'))},
        {'name': 'loyer', 'label': 'Rent (£)', 'type': 'decimal', 'required': True},
        {'name': 'periodicite', 'label': 'Billing Period', 'type': 'select', 'required': True, 'default': 'mensuel', 'options': Contrat.PERIODICITE_CHOICES},
        {'name': 'version', 'label': 'Version', 'type': 'number', 'number_mode': 'positive', 'required': True, 'default': '1'},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'brouillon', 'options': Contrat.STATUT_CHOICES},
        {'name': 'date_creation', 'label': 'Creation Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'date_envoi', 'label': "Sent Date", 'type': 'date', 'required': False},
        {'name': 'date_acceptation', 'label': "Acceptance Date", 'type': 'date', 'required': False},
    ]


def ui_contrats_list(request):
    qs = Contrat.objects.select_related('reservation__unite_logement').order_by('-date_creation', '-id_contrat')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for ct in qs:
        detail_url = reverse('accommodation:ui_contrats_detail', args=[ct.id_contrat])
        rows.append({
            'cells': [
                {'value': f'Contrat #{ct.id_contrat} (v{ct.version})', 'is_primary': True, 'url': detail_url},
                {'value': f'#{ct.reservation_id}' if ct.reservation_id else '—'},
                {'value': f'{ct.loyer} £'},
                {'value': ct.get_periodicite_display()},
                {'value': ct.occupants.count()},
                {'value': ct.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(ct.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_contrats_edit', args=[ct.id_contrat]),
            'delete_url': reverse('accommodation:ui_contrats_delete', args=[ct.id_contrat]),
        })
    return _render_list(
        request,
        page_title='Contracts',
        columns=['Contract', 'Reservation', 'Rent', 'Billing Period', 'Occupants', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_contrats_create'),
        create_label='New Contract',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Contrat.STATUT_CHOICES}],
        empty_message='No contracts recorded.',
        topbar_context='3. Bookings & Finance / Contrats',
    )


def ui_contrats_create(request):
    return _render_create(
        request,
        page_title='New Contract',
        field_specs=_contrat_field_specs(),
        create_fn=lambda d: creer_contrat(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_contrats_detail', args=[o.id_contrat]),
        cancel_url=reverse('accommodation:ui_contrats_list'),
        success_message='Contract created.',
    )


def ui_contrats_detail(request, id_contrat):
    ct = get_object_or_404(Contrat.objects.select_related('reservation__unite_logement'), pk=id_contrat)
    occupants = ct.occupants.order_by('nom', 'prenom')
    echeances = ct.echeances.order_by('date_limite', 'id_echeance')
    inspections = ct.inspections.order_by('-date_inspection', '-id_inspection')
    caution = Caution.objects.filter(contrat=ct).first()
    capacite = ct.reservation.unite_logement.capacite if ct.reservation_id else None
    return _render_detail(
        request,
        page_title=f'Contrat #{ct.id_contrat} (v{ct.version})',
        status_label=ct.get_statut_display(),
        status_badge_class=_badge_class(ct.statut),
        back_url=reverse('accommodation:ui_contrats_list'),
        edit_url=reverse('accommodation:ui_contrats_edit', args=[ct.id_contrat]),
        delete_url=reverse('accommodation:ui_contrats_delete', args=[ct.id_contrat]),
        template_name='accommodation/bloc3/contrat_detail.html',
        extra_context={
            'contrat': ct,
            'etudiants': Etudiant.objects.order_by('nom', 'prenom'),
            'occupants_count': occupants.count(),
            'capacite_unite': capacite,
            'contrat_caution': caution,
            'default_date_limite': timezone.localdate().isoformat(),
        },
        fields=[
            {'label': 'Reservation', 'value': f'#{ct.reservation_id}' if ct.reservation_id else '—', 'url': reverse('accommodation:ui_reservations_detail', args=[ct.reservation_id]) if ct.reservation_id else ''},
            {'label': 'Rent', 'value': f'{ct.loyer} £'},
            {'label': 'Billing Period', 'value': ct.get_periodicite_display()},
            {'label': 'Version', 'value': ct.version},
            {'label': 'Created', 'value': serialize_date(ct.date_creation)},
            {'label': 'Sent', 'value': serialize_date(ct.date_envoi) or '—'},
            {'label': 'Accepted', 'value': serialize_date(ct.date_acceptation) or '—'},
            {'label': 'Status', 'value': ct.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(ct.statut)},
        ],
        related_sections=[
            {
                'title': 'Occupants',
                'columns': ['Name', 'Number', 'Email'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'{e.prenom} {e.nom}'}, {'value': e.numero_etudiant}, {'value': e.email}], 'detail_url': reverse('accommodation:ui_etudiants_detail', args=[e.id_etudiant])} for e in occupants],
                'empty_message': 'No occupants recorded.',
            },
            {
                'title': 'Installments',
                'columns': ['Période', 'Amount Due', 'Due Date', 'Status'],
                'has_actions': True,
                'rows': [{'cells': [{'value': ech.periode_couverte}, {'value': f'{ech.montant_du} £'}, {'value': serialize_date(ech.date_limite)}, {'value': ech.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(ech.statut)}], 'detail_url': reverse('accommodation:ui_echeances_detail', args=[ech.id_echeance])} for ech in echeances],
                'empty_message': 'No installments generated.',
            },
            {
                'title': 'Inspections',
                'columns': ['Date', 'Type', 'Observations'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_inspections_create')}?contrat={ct.id_contrat}",
                'create_label': 'Add',
                'rows': [{'cells': [{'value': serialize_date(i.date_inspection)}, {'value': i.get_type_inspection_display()}, {'value': i.observations or '—'}], 'detail_url': reverse('accommodation:ui_inspections_detail', args=[i.id_inspection])} for i in inspections],
                'empty_message': 'No inspections recorded.',
            },
        ],
        topbar_context='3. Bookings & Finance / Contrats',
    )


def ui_contrats_ajouter_occupant(request, id_contrat):
    ct = get_object_or_404(Contrat, pk=id_contrat)
    if request.method == 'POST':
        try:
            etudiant = _resolve_fk(Etudiant, request.POST.get('id_etudiant'), 'id_etudiant')
            ajouter_occupant_contrat(ct, etudiant)
            messages.success(request, 'Occupant added to contract.')
        except (_NotFoundError, ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_contrats_detail', id_contrat=ct.id_contrat)


def ui_contrats_generer_echeances(request, id_contrat):
    ct = get_object_or_404(Contrat, pk=id_contrat)
    if request.method == 'POST':
        try:
            nb = parse_positive_int(request.POST.get('nombre_echeances', ''), 'nombre_echeances')
            premiere_date = parse_iso_date(request.POST.get('premiere_date_limite', ''), 'premiere_date_limite')
            creees = generer_echeances(ct, nb, premiere_date)
            messages.success(request, f'{len(creees)} échéance(s) générée(s).')
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_contrats_detail', id_contrat=ct.id_contrat)


def ui_contrats_edit(request, id_contrat):
    ct = get_object_or_404(Contrat, pk=id_contrat)
    return _render_edit(
        request,
        instance=ct,
        page_title=f'Modifier : Contrat #{ct.id_contrat}',
        field_specs=_contrat_field_specs(),
        success_url=reverse('accommodation:ui_contrats_detail', args=[ct.id_contrat]),
        cancel_url=reverse('accommodation:ui_contrats_detail', args=[ct.id_contrat]),
    )


def ui_contrats_delete(request, id_contrat):
    ct = get_object_or_404(Contrat, pk=id_contrat)
    return _render_delete(
        request,
        instance=ct,
        page_title=f'Supprimer : Contrat #{ct.id_contrat}',
        object_label=str(ct),
        cancel_url=reverse('accommodation:ui_contrats_detail', args=[ct.id_contrat]),
        success_url=reverse('accommodation:ui_contrats_list'),
    )


def _inspection_field_specs():
    return [
        {'name': 'contrat', 'label': 'Contract', 'type': 'fk', 'model': Contrat, 'required': True, 'options': _fk_options(Contrat.objects.order_by('-id_contrat'))},
        {'name': 'type_inspection', 'label': "Inspection Type", 'type': 'select', 'required': True, 'options': Inspection.TYPE_CHOICES},
        {'name': 'date_inspection', 'label': 'Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'observations', 'label': 'Observations', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_inspections_list(request):
    qs = Inspection.objects.select_related('contrat').order_by('-date_inspection', '-id_inspection')
    rows = []
    for i in qs:
        detail_url = reverse('accommodation:ui_inspections_detail', args=[i.id_inspection])
        rows.append({
            'cells': [
                {'value': f'Inspection #{i.id_inspection}', 'is_primary': True, 'url': detail_url},
                {'value': f'Contrat #{i.contrat_id}'},
                {'value': i.get_type_inspection_display()},
                {'value': serialize_date(i.date_inspection)},
                {'value': i.elements.count()},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_inspections_edit', args=[i.id_inspection]),
            'delete_url': reverse('accommodation:ui_inspections_delete', args=[i.id_inspection]),
        })
    return _render_list(
        request,
        page_title='Inspections',
        columns=['Inspection', 'Contract', 'Type', 'Date', 'Items'],
        rows=rows,
        create_url=reverse('accommodation:ui_inspections_create'),
        create_label='New Inspection',
        empty_message='No inspections recorded.',
        topbar_context='3. Bookings & Finance / Inspections',
    )


def ui_inspections_create(request):
    specs = _apply_get_defaults(_inspection_field_specs(), request, {'contrat': 'contrat'})
    return _render_create(
        request,
        page_title='New Inspection',
        field_specs=specs,
        create_fn=lambda d: creer_inspection(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_inspections_detail', args=[o.id_inspection]),
        cancel_url=reverse('accommodation:ui_inspections_list'),
        success_message='Inspection created.',
    )


def ui_inspections_detail(request, id_inspection):
    i = get_object_or_404(Inspection.objects.select_related('contrat'), pk=id_inspection)
    return _render_detail(
        request,
        page_title=f'Inspection #{i.id_inspection}',
        back_url=reverse('accommodation:ui_inspections_list'),
        edit_url=reverse('accommodation:ui_inspections_edit', args=[i.id_inspection]),
        delete_url=reverse('accommodation:ui_inspections_delete', args=[i.id_inspection]),
        template_name='accommodation/bloc3/inspection_detail.html',
        extra_context={'inspection': i},
        fields=[
            {'label': 'Contract', 'value': f'#{i.contrat_id}', 'url': reverse('accommodation:ui_contrats_detail', args=[i.contrat_id])},
            {'label': 'Type', 'value': i.get_type_inspection_display()},
            {'label': 'Date', 'value': serialize_date(i.date_inspection)},
            {'label': 'Observations', 'value': i.observations, 'is_long': True},
        ],
        related_sections=[
            {
                'title': "Inventory Items",
                'columns': ['Name', 'Condition', 'Comment'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_elements_inventaire_create')}?inspection={i.id_inspection}",
                'create_label': 'Add Item',
                'rows': [{'cells': [{'value': el.nom}, {'value': el.etat}, {'value': el.commentaire or '—'}], 'detail_url': reverse('accommodation:ui_elements_inventaire_detail', args=[el.id_element]), 'edit_url': reverse('accommodation:ui_elements_inventaire_edit', args=[el.id_element])} for el in i.elements.order_by('id_element')],
                'empty_message': "No inventory items.",
            }
        ],
        topbar_context='3. Bookings & Finance / Inspections',
    )


def ui_inspections_edit(request, id_inspection):
    i = get_object_or_404(Inspection, pk=id_inspection)
    return _render_edit(
        request,
        instance=i,
        page_title=f'Modifier : Inspection #{i.id_inspection}',
        field_specs=_inspection_field_specs(),
        success_url=reverse('accommodation:ui_inspections_detail', args=[i.id_inspection]),
        cancel_url=reverse('accommodation:ui_inspections_detail', args=[i.id_inspection]),
    )


def ui_inspections_delete(request, id_inspection):
    i = get_object_or_404(Inspection, pk=id_inspection)
    return _render_delete(
        request,
        instance=i,
        page_title=f'Supprimer : Inspection #{i.id_inspection}',
        object_label=str(i),
        cancel_url=reverse('accommodation:ui_inspections_detail', args=[i.id_inspection]),
        success_url=reverse('accommodation:ui_inspections_list'),
    )


def _element_field_specs():
    return [
        {'name': 'inspection', 'label': 'Inspection', 'type': 'fk', 'model': Inspection, 'required': True, 'options': _fk_options(Inspection.objects.order_by('-id_inspection'))},
        {'name': 'nom', 'label': "Item Name", 'type': 'text', 'required': True},
        {'name': 'etat', 'label': 'Condition', 'type': 'text', 'required': True, 'placeholder': 'e.g. Good condition'},
        {'name': 'commentaire', 'label': 'Comment', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_elements_inventaire_list(request):
    qs = ElementInventaire.objects.select_related('inspection').order_by('id_element')
    rows = []
    for el in qs:
        detail_url = reverse('accommodation:ui_elements_inventaire_detail', args=[el.id_element])
        rows.append({
            'cells': [{'value': el.nom, 'is_primary': True, 'url': detail_url}, {'value': f'Inspection #{el.inspection_id}'}, {'value': el.etat}, {'value': el.commentaire or '—'}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_elements_inventaire_edit', args=[el.id_element]),
            'delete_url': reverse('accommodation:ui_elements_inventaire_delete', args=[el.id_element]),
        })
    return _render_list(
        request,
        page_title="Inventory Items",
        columns=['Name', 'Inspection', 'Condition', 'Comment'],
        rows=rows,
        create_url=reverse('accommodation:ui_elements_inventaire_create'),
        create_label='New Item',
        empty_message="No inventory items.",
        topbar_context="3. Bookings & Finance / Inventory Items",
    )


def ui_elements_inventaire_create(request):
    specs = _apply_get_defaults(_element_field_specs(), request, {'inspection': 'inspection'})
    return _render_create(
        request,
        page_title="New Inventory Item",
        field_specs=specs,
        create_fn=lambda d: creer_element_inventaire(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_inspections_detail', args=[o.inspection_id]),
        cancel_url=reverse('accommodation:ui_elements_inventaire_list'),
        success_message="Inventory item added.",
    )


def ui_elements_inventaire_detail(request, id_element):
    el = get_object_or_404(ElementInventaire.objects.select_related('inspection'), pk=id_element)
    return _render_detail(
        request,
        page_title=el.nom,
        back_url=reverse('accommodation:ui_elements_inventaire_list'),
        edit_url=reverse('accommodation:ui_elements_inventaire_edit', args=[el.id_element]),
        delete_url=reverse('accommodation:ui_elements_inventaire_delete', args=[el.id_element]),
        fields=[
            {'label': 'Inspection', 'value': f'#{el.inspection_id}', 'url': reverse('accommodation:ui_inspections_detail', args=[el.inspection_id])},
            {'label': 'Name', 'value': el.nom},
            {'label': 'Condition', 'value': el.etat},
            {'label': 'Comment', 'value': el.commentaire, 'is_long': True},
        ],
        topbar_context="3. Bookings & Finance / Inventory Items",
    )


def ui_elements_inventaire_edit(request, id_element):
    el = get_object_or_404(ElementInventaire, pk=id_element)
    return _render_edit(
        request,
        instance=el,
        page_title=f'Modifier : {el.nom}',
        field_specs=_element_field_specs(),
        success_url=reverse('accommodation:ui_elements_inventaire_detail', args=[el.id_element]),
        cancel_url=reverse('accommodation:ui_elements_inventaire_detail', args=[el.id_element]),
    )


def ui_elements_inventaire_delete(request, id_element):
    el = get_object_or_404(ElementInventaire, pk=id_element)
    return _render_delete(
        request,
        instance=el,
        page_title=f'Supprimer : {el.nom}',
        object_label=str(el),
        cancel_url=reverse('accommodation:ui_elements_inventaire_detail', args=[el.id_element]),
        success_url=reverse('accommodation:ui_elements_inventaire_list'),
    )


def _verification_field_specs():
    return [
        {'name': 'etudiant', 'label': 'Student', 'type': 'fk', 'model': Etudiant, 'required': True, 'options': _fk_options(Etudiant.objects.order_by('nom', 'prenom'))},
        {'name': 'date_verification', 'label': 'Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'methode', 'label': 'Method', 'type': 'text', 'required': True},
        {'name': 'resultat', 'label': 'Result', 'type': 'text', 'required': True},
    ]


def ui_verifications_location_list(request):
    qs = VerificationLocation.objects.select_related('etudiant').order_by('-date_verification', '-id_verification')
    rows = []
    for v in qs:
        detail_url = reverse('accommodation:ui_verifications_location_detail', args=[v.id_verification])
        rows.append({
            'cells': [{'value': f'#{v.id_verification}', 'is_primary': True, 'url': detail_url}, {'value': str(v.etudiant)}, {'value': serialize_date(v.date_verification)}, {'value': v.methode}, {'value': v.resultat}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_verifications_location_edit', args=[v.id_verification]),
            'delete_url': reverse('accommodation:ui_verifications_location_delete', args=[v.id_verification]),
        })
    return _render_list(
        request,
        page_title='Verifications de location',
        columns=['ID', 'Student', 'Date', 'Method', 'Result'],
        rows=rows,
        create_url=reverse('accommodation:ui_verifications_location_create'),
        create_label='New Verification',
        empty_message='No verifications recorded.',
        topbar_context='3. Bookings & Finance / Right-to-Rent Verifications',
    )


def ui_verifications_location_create(request):
    specs = _apply_get_defaults(_verification_field_specs(), request, {'etudiant': 'etudiant'})
    return _render_create(
        request,
        page_title='New Right-to-Rent Verification',
        field_specs=specs,
        create_fn=lambda d: creer_verification_location(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_verifications_location_detail', args=[o.id_verification]),
        cancel_url=reverse('accommodation:ui_verifications_location_list'),
        success_message='Verification enregistrée.',
    )


def ui_verifications_location_detail(request, id_verification):
    v = get_object_or_404(VerificationLocation.objects.select_related('etudiant'), pk=id_verification)
    return _render_detail(
        request,
        page_title=f'Vérification #{v.id_verification}',
        back_url=reverse('accommodation:ui_verifications_location_list'),
        edit_url=reverse('accommodation:ui_verifications_location_edit', args=[v.id_verification]),
        delete_url=reverse('accommodation:ui_verifications_location_delete', args=[v.id_verification]),
        fields=[
            {'label': 'Student', 'value': str(v.etudiant), 'url': reverse('accommodation:ui_etudiants_detail', args=[v.etudiant_id])},
            {'label': 'Date', 'value': serialize_date(v.date_verification)},
            {'label': 'Method', 'value': v.methode},
            {'label': 'Result', 'value': v.resultat},
        ],
        topbar_context='3. Bookings & Finance / Right-to-Rent Verifications',
    )


def ui_verifications_location_edit(request, id_verification):
    v = get_object_or_404(VerificationLocation, pk=id_verification)
    return _render_edit(
        request,
        instance=v,
        page_title=f'Modifier : Vérification #{v.id_verification}',
        field_specs=_verification_field_specs(),
        success_url=reverse('accommodation:ui_verifications_location_detail', args=[v.id_verification]),
        cancel_url=reverse('accommodation:ui_verifications_location_detail', args=[v.id_verification]),
    )


def ui_verifications_location_delete(request, id_verification):
    v = get_object_or_404(VerificationLocation, pk=id_verification)
    return _render_delete(
        request,
        instance=v,
        page_title=f'Supprimer : Vérification #{v.id_verification}',
        object_label=str(v),
        cancel_url=reverse('accommodation:ui_verifications_location_detail', args=[v.id_verification]),
        success_url=reverse('accommodation:ui_verifications_location_list'),
    )


def _echeance_field_specs():
    return [
        {'name': 'contrat', 'label': 'Contract', 'type': 'fk', 'model': Contrat, 'required': True, 'options': _fk_options(Contrat.objects.order_by('-id_contrat'))},
        {'name': 'montant_du', 'label': 'Amount Due (£)', 'type': 'decimal', 'required': True},
        {'name': 'date_limite', 'label': 'Due Date', 'type': 'date', 'required': True},
        {'name': 'periode_couverte', 'label': 'Period Covered', 'type': 'text', 'required': True},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'a_payer', 'options': Echeance.STATUT_CHOICES},
    ]


def ui_echeances_list(request):
    qs = Echeance.objects.select_related('contrat').order_by('date_limite', 'id_echeance')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for e in qs:
        detail_url = reverse('accommodation:ui_echeances_detail', args=[e.id_echeance])
        rows.append({
            'cells': [
                {'value': f'#{e.id_echeance} - {e.periode_couverte}', 'is_primary': True, 'url': detail_url},
                {'value': f'Contrat #{e.contrat_id}'},
                {'value': f'{e.montant_du} £'},
                {'value': serialize_date(e.date_limite)},
                {'value': e.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(e.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_echeances_edit', args=[e.id_echeance]),
            'delete_url': reverse('accommodation:ui_echeances_delete', args=[e.id_echeance]),
        })
    return _render_list(
        request,
        page_title='Installments',
        columns=['Installment', 'Contract', 'Amount Due', 'Due Date', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_echeances_create'),
        create_label='New Installment',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Echeance.STATUT_CHOICES}],
        empty_message='No installments recorded.',
        topbar_context='3. Bookings & Finance / Échéances',
    )


def ui_echeances_create(request):
    specs = _apply_get_defaults(_echeance_field_specs(), request, {'contrat': 'contrat'})
    return _render_create(
        request,
        page_title='New Installment',
        field_specs=specs,
        create_fn=lambda d: creer_echeance(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_echeances_detail', args=[o.id_echeance]),
        cancel_url=reverse('accommodation:ui_echeances_list'),
        success_message='Installment created.',
    )


def ui_echeances_detail(request, id_echeance):
    e = get_object_or_404(Echeance.objects.select_related('contrat'), pk=id_echeance)
    facture = Facture.objects.filter(echeance=e).first()
    return _render_detail(
        request,
        page_title=f'Échéance #{e.id_echeance}',
        status_label=e.get_statut_display(),
        status_badge_class=_badge_class(e.statut),
        back_url=reverse('accommodation:ui_echeances_list'),
        edit_url=reverse('accommodation:ui_echeances_edit', args=[e.id_echeance]),
        delete_url=reverse('accommodation:ui_echeances_delete', args=[e.id_echeance]),
        template_name='accommodation/bloc3/echeance_detail.html',
        extra_context={'echeance': e, 'echeance_facture': facture, 'default_date_emission': timezone.localdate().isoformat()},
        fields=[
            {'label': 'Contract', 'value': f'#{e.contrat_id}', 'url': reverse('accommodation:ui_contrats_detail', args=[e.contrat_id])},
            {'label': 'Period Covered', 'value': e.periode_couverte},
            {'label': 'Amount Due', 'value': f'{e.montant_du} £'},
            {'label': 'Due Date', 'value': serialize_date(e.date_limite)},
            {'label': 'Status', 'value': e.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(e.statut)},
        ],
        topbar_context='3. Bookings & Finance / Échéances',
    )


def ui_echeances_facturer(request, id_echeance):
    e = get_object_or_404(Echeance, pk=id_echeance)
    if request.method == 'POST':
        try:
            raw_date = request.POST.get('date_emission', '').strip()
            date_emission = parse_iso_date(raw_date, 'date_emission') if raw_date else None
            facture = facturer_echeance(e, date_emission=date_emission)
            messages.success(request, 'Invoice issued for this installment.')
            return redirect('accommodation:ui_factures_detail', id_facture=facture.id_facture)
        except (ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_echeances_detail', id_echeance=e.id_echeance)


def ui_echeances_edit(request, id_echeance):
    e = get_object_or_404(Echeance, pk=id_echeance)
    return _render_edit(
        request,
        instance=e,
        page_title=f'Modifier : Échéance #{e.id_echeance}',
        field_specs=_echeance_field_specs(),
        success_url=reverse('accommodation:ui_echeances_detail', args=[e.id_echeance]),
        cancel_url=reverse('accommodation:ui_echeances_detail', args=[e.id_echeance]),
    )


def ui_echeances_delete(request, id_echeance):
    e = get_object_or_404(Echeance, pk=id_echeance)
    return _render_delete(
        request,
        instance=e,
        page_title=f'Supprimer : Échéance #{e.id_echeance}',
        object_label=str(e),
        cancel_url=reverse('accommodation:ui_echeances_detail', args=[e.id_echeance]),
        success_url=reverse('accommodation:ui_echeances_list'),
    )


def _facture_field_specs():
    return [
        {'name': 'echeance', 'label': 'Installment (optional)', 'type': 'fk', 'model': Echeance, 'required': False, 'options': _fk_options(Echeance.objects.order_by('-id_echeance'))},
        {'name': 'date_emission', 'label': "Issue Date", 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'montant_total', 'label': 'Total Amount (£)', 'type': 'decimal', 'required': True},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'emise', 'options': Facture.STATUT_CHOICES},
    ]


def ui_factures_list(request):
    qs = Facture.objects.select_related('echeance').order_by('-date_emission', '-id_facture')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for f in qs:
        detail_url = reverse('accommodation:ui_factures_detail', args=[f.id_facture])
        rows.append({
            'cells': [
                {'value': f'Facture #{f.id_facture}', 'is_primary': True, 'url': detail_url},
                {'value': f'#{f.echeance_id}' if f.echeance_id else '—'},
                {'value': serialize_date(f.date_emission)},
                {'value': f'{f.montant_total} £'},
                {'value': f.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(f.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_factures_edit', args=[f.id_facture]),
            'delete_url': reverse('accommodation:ui_factures_delete', args=[f.id_facture]),
        })
    return _render_list(
        request,
        page_title='Invoices',
        columns=['Invoice', 'Installment', 'Issued', 'Total Amount', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_factures_create'),
        create_label='New Invoice',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Facture.STATUT_CHOICES}],
        empty_message='No invoices recorded.',
        topbar_context='3. Bookings & Finance / Factures',
    )


def ui_factures_create(request):
    return _render_create(
        request,
        page_title='New Invoice',
        field_specs=_facture_field_specs(),
        create_fn=lambda d: creer_facture(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_factures_detail', args=[o.id_facture]),
        cancel_url=reverse('accommodation:ui_factures_list'),
        success_message='Invoice created.',
    )


def ui_factures_detail(request, id_facture):
    f = get_object_or_404(Facture.objects.select_related('echeance'), pk=id_facture)
    reglements = f.reglements.select_related('paiement').order_by('id')
    total_regle = reglements.aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0.00')
    reste = max(f.montant_total - total_regle, Decimal('0.00'))
    return _render_detail(
        request,
        page_title=f'Facture #{f.id_facture}',
        status_label=f.get_statut_display(),
        status_badge_class=_badge_class(f.statut),
        back_url=reverse('accommodation:ui_factures_list'),
        edit_url=reverse('accommodation:ui_factures_edit', args=[f.id_facture]),
        delete_url=reverse('accommodation:ui_factures_delete', args=[f.id_facture]),
        template_name='accommodation/bloc3/facture_detail.html',
        extra_context={'facture': f, 'total_regle': total_regle, 'reste_a_payer': reste},
        fields=[
            {'label': 'Installment', 'value': f'#{f.echeance_id}' if f.echeance_id else '—', 'url': reverse('accommodation:ui_echeances_detail', args=[f.echeance_id]) if f.echeance_id else ''},
            {'label': 'Issue Date', 'value': serialize_date(f.date_emission)},
            {'label': 'Total Amount', 'value': f'{f.montant_total} £'},
            {'label': 'Status', 'value': f.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(f.statut)},
        ],
        related_sections=[
            {
                'title': 'Allocated Payments',
                'columns': ['Payment', 'Reference', 'Allocated Amount'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'#{rg.paiement_id}', 'url': reverse('accommodation:ui_paiements_detail', args=[rg.paiement_id])}, {'value': rg.paiement.reference}, {'value': f'{rg.montant_affecte} £'}], 'detail_url': reverse('accommodation:ui_reglements_factures_detail', args=[rg.pk]), 'edit_url': reverse('accommodation:ui_reglements_factures_edit', args=[rg.pk])} for rg in reglements],
                'empty_message': 'No allocated payments.',
            }
        ],
        topbar_context='3. Bookings & Finance / Factures',
    )


def ui_factures_edit(request, id_facture):
    f = get_object_or_404(Facture, pk=id_facture)
    return _render_edit(
        request,
        instance=f,
        page_title=f'Modifier : Facture #{f.id_facture}',
        field_specs=_facture_field_specs(),
        success_url=reverse('accommodation:ui_factures_detail', args=[f.id_facture]),
        cancel_url=reverse('accommodation:ui_factures_detail', args=[f.id_facture]),
    )


def ui_factures_delete(request, id_facture):
    f = get_object_or_404(Facture, pk=id_facture)
    return _render_delete(
        request,
        instance=f,
        page_title=f'Supprimer : Facture #{f.id_facture}',
        object_label=str(f),
        cancel_url=reverse('accommodation:ui_factures_detail', args=[f.id_facture]),
        success_url=reverse('accommodation:ui_factures_list'),
    )


def _paiement_field_specs():
    return [
        {'name': 'reference', 'label': 'Reference', 'type': 'text', 'required': True},
        {'name': 'montant', 'label': 'Amount (£)', 'type': 'decimal', 'required': True},
        {'name': 'methode', 'label': 'Method', 'type': 'text', 'required': True, 'placeholder': 'e.g. Bank transfer'},
        {'name': 'date_paiement', 'label': 'Payment Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'recu', 'options': Paiement.STATUT_CHOICES},
    ]


def ui_paiements_list(request):
    qs = Paiement.objects.order_by('-date_paiement', '-id_paiement')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for p in qs:
        detail_url = reverse('accommodation:ui_paiements_detail', args=[p.id_paiement])
        rows.append({
            'cells': [
                {'value': p.reference, 'is_primary': True, 'url': detail_url},
                {'value': f'{p.montant} £'},
                {'value': p.methode},
                {'value': serialize_date(p.date_paiement)},
                {'value': p.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(p.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_paiements_edit', args=[p.id_paiement]),
            'delete_url': reverse('accommodation:ui_paiements_delete', args=[p.id_paiement]),
        })
    return _render_list(
        request,
        page_title='Payments',
        columns=['Reference', 'Amount', 'Method', 'Date', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_paiements_create'),
        create_label='New Payment',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Paiement.STATUT_CHOICES}],
        empty_message='No payments recorded.',
        topbar_context='3. Bookings & Finance / Paiements',
    )


def ui_paiements_create(request):
    return _render_create(
        request,
        page_title='New Payment',
        field_specs=_paiement_field_specs(),
        create_fn=lambda d: creer_paiement(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_paiements_detail', args=[o.id_paiement]),
        cancel_url=reverse('accommodation:ui_paiements_list'),
        success_message='Payment recorded.',
    )


def ui_paiements_detail(request, id_paiement):
    p = get_object_or_404(Paiement, pk=id_paiement)
    reglements = p.reglements.select_related('facture').order_by('id')
    total_affecte = reglements.aggregate(total=Sum('montant_affecte'))['total'] or Decimal('0.00')
    reste = max(p.montant - total_affecte, Decimal('0.00'))
    return _render_detail(
        request,
        page_title=f'Paiement {p.reference}',
        status_label=p.get_statut_display(),
        status_badge_class=_badge_class(p.statut),
        back_url=reverse('accommodation:ui_paiements_list'),
        edit_url=reverse('accommodation:ui_paiements_edit', args=[p.id_paiement]),
        delete_url=reverse('accommodation:ui_paiements_delete', args=[p.id_paiement]),
        template_name='accommodation/bloc3/paiement_detail.html',
        extra_context={
            'paiement': p,
            'total_affecte': total_affecte,
            'reste_disponible': reste,
            'factures': Facture.objects.order_by('-id_facture'),
        },
        fields=[
            {'label': 'Reference', 'value': p.reference},
            {'label': 'Amount', 'value': f'{p.montant} £'},
            {'label': 'Method', 'value': p.methode},
            {'label': 'Date', 'value': serialize_date(p.date_paiement)},
            {'label': 'Status', 'value': p.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(p.statut)},
        ],
        related_sections=[
            {
                'title': 'Invoice Allocations',
                'columns': ['Invoice', 'Allocated Amount'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'Facture #{rg.facture_id}', 'url': reverse('accommodation:ui_factures_detail', args=[rg.facture_id])}, {'value': f'{rg.montant_affecte} £'}], 'detail_url': reverse('accommodation:ui_reglements_factures_detail', args=[rg.pk]), 'edit_url': reverse('accommodation:ui_reglements_factures_edit', args=[rg.pk])} for rg in reglements],
                'empty_message': 'No allocations for this payment.',
            }
        ],
        topbar_context='3. Bookings & Finance / Paiements',
    )


def ui_paiements_affecter(request, id_paiement):
    p = get_object_or_404(Paiement, pk=id_paiement)
    if request.method == 'POST':
        try:
            facture = _resolve_fk(Facture, request.POST.get('id_facture'), 'id_facture')
            montant = parse_decimal(request.POST.get('montant_affecte', ''), 'montant_affecte')
            affecter_paiement_facture(p, facture, montant)
            messages.success(request, 'Payment allocated to invoice.')
        except (_NotFoundError, ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_paiements_detail', id_paiement=p.id_paiement)


def ui_paiements_edit(request, id_paiement):
    p = get_object_or_404(Paiement, pk=id_paiement)
    return _render_edit(
        request,
        instance=p,
        page_title=f'Modifier : Paiement {p.reference}',
        field_specs=_paiement_field_specs(),
        success_url=reverse('accommodation:ui_paiements_detail', args=[p.id_paiement]),
        cancel_url=reverse('accommodation:ui_paiements_detail', args=[p.id_paiement]),
        conflict_message='A payment with this reference already exists.',
    )


def ui_paiements_delete(request, id_paiement):
    p = get_object_or_404(Paiement, pk=id_paiement)
    return _render_delete(
        request,
        instance=p,
        page_title=f'Supprimer : Paiement {p.reference}',
        object_label=str(p),
        cancel_url=reverse('accommodation:ui_paiements_detail', args=[p.id_paiement]),
        success_url=reverse('accommodation:ui_paiements_list'),
    )


def _reglement_field_specs():
    return [
        {'name': 'paiement', 'label': 'Payment', 'type': 'fk', 'model': Paiement, 'required': True, 'options': _fk_options(Paiement.objects.order_by('-id_paiement'))},
        {'name': 'facture', 'label': 'Invoice', 'type': 'fk', 'model': Facture, 'required': True, 'options': _fk_options(Facture.objects.order_by('-id_facture'))},
        {'name': 'montant_affecte', 'label': 'Allocated Amount (£)', 'type': 'decimal', 'required': True},
    ]


def ui_reglements_factures_list(request):
    qs = ReglementFacture.objects.select_related('paiement', 'facture').order_by('id')
    rows = []
    for rg in qs:
        detail_url = reverse('accommodation:ui_reglements_factures_detail', args=[rg.pk])
        rows.append({
            'cells': [{'value': f'#{rg.pk}', 'is_primary': True, 'url': detail_url}, {'value': str(rg.paiement)}, {'value': str(rg.facture)}, {'value': f'{rg.montant_affecte} £'}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_reglements_factures_edit', args=[rg.pk]),
            'delete_url': reverse('accommodation:ui_reglements_factures_delete', args=[rg.pk]),
        })
    return _render_list(
        request,
        page_title='Invoice Allocations',
        columns=['ID', 'Payment', 'Invoice', 'Allocated Amount'],
        rows=rows,
        create_url=reverse('accommodation:ui_reglements_factures_create'),
        create_label='New Allocation',
        empty_message='No allocations recorded.',
        topbar_context='3. Bookings & Finance / Invoice Allocations',
    )


def ui_reglements_factures_create(request):
    specs = _apply_get_defaults(_reglement_field_specs(), request, {'paiement': 'paiement', 'facture': 'facture'})
    return _render_create(
        request,
        page_title='New Invoice Allocation',
        field_specs=specs,
        create_fn=lambda d: affecter_paiement_facture(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_reglements_factures_detail', args=[o.pk]),
        cancel_url=reverse('accommodation:ui_reglements_factures_list'),
        success_message='Allocation recorded.',
    )


def ui_reglements_factures_detail(request, id_reglement):
    rg = get_object_or_404(ReglementFacture.objects.select_related('paiement', 'facture'), pk=id_reglement)
    return _render_detail(
        request,
        page_title=f'Règlement #{rg.pk}',
        back_url=reverse('accommodation:ui_reglements_factures_list'),
        edit_url=reverse('accommodation:ui_reglements_factures_edit', args=[rg.pk]),
        delete_url=reverse('accommodation:ui_reglements_factures_delete', args=[rg.pk]),
        fields=[
            {'label': 'Payment', 'value': str(rg.paiement), 'url': reverse('accommodation:ui_paiements_detail', args=[rg.paiement_id])},
            {'label': 'Invoice', 'value': str(rg.facture), 'url': reverse('accommodation:ui_factures_detail', args=[rg.facture_id])},
            {'label': 'Allocated Amount', 'value': f'{rg.montant_affecte} £'},
        ],
        topbar_context='3. Bookings & Finance / Invoice Allocations',
    )


def ui_reglements_factures_edit(request, id_reglement):
    rg = get_object_or_404(ReglementFacture, pk=id_reglement)
    return _render_edit(
        request,
        instance=rg,
        page_title=f'Modifier : Règlement #{rg.pk}',
        field_specs=_reglement_field_specs(),
        success_url=reverse('accommodation:ui_reglements_factures_detail', args=[rg.pk]),
        cancel_url=reverse('accommodation:ui_reglements_factures_detail', args=[rg.pk]),
    )


def ui_reglements_factures_delete(request, id_reglement):
    rg = get_object_or_404(ReglementFacture, pk=id_reglement)
    return _render_delete(
        request,
        instance=rg,
        page_title=f'Supprimer : Règlement #{rg.pk}',
        object_label=str(rg),
        cancel_url=reverse('accommodation:ui_reglements_factures_detail', args=[rg.pk]),
        success_url=reverse('accommodation:ui_reglements_factures_list'),
    )


def _caution_field_specs():
    return [
        {'name': 'contrat', 'label': 'Contract (optionnel)', 'type': 'fk', 'model': Contrat, 'required': False, 'options': _fk_options(Contrat.objects.order_by('-id_contrat'))},
        {'name': 'montant_initial', 'label': 'Initial Amount (£)', 'type': 'decimal', 'required': True},
        {'name': 'date_reception', 'label': 'Date Received', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
    ]


def ui_cautions_list(request):
    qs = Caution.objects.select_related('contrat').order_by('-date_reception', '-id_caution')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for c in qs:
        detail_url = reverse('accommodation:ui_cautions_detail', args=[c.id_caution])
        rows.append({
            'cells': [
                {'value': f'Caution #{c.id_caution}', 'is_primary': True, 'url': detail_url},
                {'value': f'Contrat #{c.contrat_id}' if c.contrat_id else '—'},
                {'value': f'{c.montant_initial} £'},
                {'value': f'{calculer_solde_caution(c)} £'},
                {'value': c.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(c.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_cautions_edit', args=[c.id_caution]),
            'delete_url': reverse('accommodation:ui_cautions_delete', args=[c.id_caution]),
        })
    return _render_list(
        request,
        page_title='Deposits',
        columns=['Deposit', 'Contract', 'Initial Amount', 'Remaining Balance', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_cautions_create'),
        create_label='New Deposit',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Caution.STATUT_CHOICES}],
        empty_message='No deposits recorded.',
        topbar_context='3. Bookings & Finance / Cautions',
    )


def ui_cautions_create(request):
    specs = _apply_get_defaults(_caution_field_specs(), request, {'contrat': 'contrat'})
    return _render_create(
        request,
        page_title='New Deposit',
        field_specs=specs,
        create_fn=lambda d: creer_caution(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_cautions_detail', args=[o.id_caution]),
        cancel_url=reverse('accommodation:ui_cautions_list'),
        success_message='Deposit recorded.',
    )


def ui_cautions_detail(request, id_caution):
    c = get_object_or_404(Caution.objects.select_related('contrat'), pk=id_caution)
    deductions = c.deductions.order_by('-date_deduction', '-id_deduction')
    remboursements = c.remboursements.order_by('-date_remboursement', '-id_remboursement')
    total_ded = deductions.aggregate(total=Sum('montant'))['total'] or Decimal('0.00')
    total_remb = remboursements.aggregate(total=Sum('montant'))['total'] or Decimal('0.00')
    solde = c.montant_initial - total_ded - total_remb
    return _render_detail(
        request,
        page_title=f'Caution #{c.id_caution}',
        status_label=c.get_statut_display(),
        status_badge_class=_badge_class(c.statut),
        back_url=reverse('accommodation:ui_cautions_list'),
        edit_url=reverse('accommodation:ui_cautions_edit', args=[c.id_caution]),
        delete_url=reverse('accommodation:ui_cautions_delete', args=[c.id_caution]),
        template_name='accommodation/bloc3/caution_detail.html',
        extra_context={'caution': c, 'total_deductions': total_ded, 'total_remboursements': total_remb, 'solde': solde},
        fields=[
            {'label': 'Contract', 'value': f'#{c.contrat_id}' if c.contrat_id else '—', 'url': reverse('accommodation:ui_contrats_detail', args=[c.contrat_id]) if c.contrat_id else ''},
            {'label': 'Initial Amount', 'value': f'{c.montant_initial} £'},
            {'label': 'Date Received', 'value': serialize_date(c.date_reception)},
            {'label': 'Status', 'value': c.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(c.statut)},
        ],
        related_sections=[
            {
                'title': 'Deductions',
                'columns': ['Amount', 'Reason', 'Date'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_deductions_create')}?caution={c.id_caution}",
                'create_label': 'Add',
                'rows': [{'cells': [{'value': f'{d.montant} £'}, {'value': d.motif}, {'value': serialize_date(d.date_deduction)}], 'detail_url': reverse('accommodation:ui_deductions_detail', args=[d.id_deduction])} for d in deductions],
                'empty_message': 'No deductions.',
            },
            {
                'title': 'Refunds',
                'columns': ['Reference', 'Amount', 'Date'],
                'has_actions': True,
                'create_url': f"{reverse('accommodation:ui_remboursements_create')}?caution={c.id_caution}",
                'create_label': 'Add',
                'rows': [{'cells': [{'value': r.reference}, {'value': f'{r.montant} £'}, {'value': serialize_date(r.date_remboursement)}], 'detail_url': reverse('accommodation:ui_remboursements_detail', args=[r.id_remboursement])} for r in remboursements],
                'empty_message': 'No refunds.',
            },
        ],
        topbar_context='3. Bookings & Finance / Cautions',
    )


def ui_cautions_edit(request, id_caution):
    c = get_object_or_404(Caution, pk=id_caution)
    return _render_edit(
        request,
        instance=c,
        page_title=f'Modifier : Caution #{c.id_caution}',
        field_specs=_caution_field_specs(),
        success_url=reverse('accommodation:ui_cautions_detail', args=[c.id_caution]),
        cancel_url=reverse('accommodation:ui_cautions_detail', args=[c.id_caution]),
    )


def ui_cautions_delete(request, id_caution):
    c = get_object_or_404(Caution, pk=id_caution)
    return _render_delete(
        request,
        instance=c,
        page_title=f'Supprimer : Caution #{c.id_caution}',
        object_label=str(c),
        cancel_url=reverse('accommodation:ui_cautions_detail', args=[c.id_caution]),
        success_url=reverse('accommodation:ui_cautions_list'),
    )


def _deduction_field_specs():
    return [
        {'name': 'caution', 'label': 'Deposit', 'type': 'fk', 'model': Caution, 'required': True, 'options': _fk_options(Caution.objects.order_by('-id_caution'))},
        {'name': 'montant', 'label': 'Amount (£)', 'type': 'decimal', 'required': True},
        {'name': 'date_deduction', 'label': 'Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
        {'name': 'motif', 'label': 'Reason', 'type': 'text', 'required': True, 'full_width': True},
    ]


def ui_deductions_list(request):
    qs = Deduction.objects.select_related('caution').order_by('-date_deduction', '-id_deduction')
    rows = []
    for d in qs:
        detail_url = reverse('accommodation:ui_deductions_detail', args=[d.id_deduction])
        rows.append({
            'cells': [{'value': f'#{d.id_deduction}', 'is_primary': True, 'url': detail_url}, {'value': f'Caution #{d.caution_id}'}, {'value': f'{d.montant} £'}, {'value': d.motif}, {'value': serialize_date(d.date_deduction)}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_deductions_edit', args=[d.id_deduction]),
            'delete_url': reverse('accommodation:ui_deductions_delete', args=[d.id_deduction]),
        })
    return _render_list(
        request,
        page_title='Deductions',
        columns=['ID', 'Deposit', 'Amount', 'Reason', 'Date'],
        rows=rows,
        create_url=reverse('accommodation:ui_deductions_create'),
        create_label='New Deduction',
        empty_message='No deductions recorded.',
        topbar_context='3. Bookings & Finance / Deductions',
    )


def ui_deductions_create(request):
    specs = _apply_get_defaults(_deduction_field_specs(), request, {'caution': 'caution'})
    return _render_create(
        request,
        page_title='New Deduction',
        field_specs=specs,
        create_fn=lambda d: ajouter_deduction(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_cautions_detail', args=[o.caution_id]),
        cancel_url=reverse('accommodation:ui_deductions_list'),
        success_message='Deduction enregistrée.',
    )


def ui_deductions_detail(request, id_deduction):
    d = get_object_or_404(Deduction.objects.select_related('caution'), pk=id_deduction)
    return _render_detail(
        request,
        page_title=f'Déduction #{d.id_deduction}',
        back_url=reverse('accommodation:ui_deductions_list'),
        edit_url=reverse('accommodation:ui_deductions_edit', args=[d.id_deduction]),
        delete_url=reverse('accommodation:ui_deductions_delete', args=[d.id_deduction]),
        fields=[
            {'label': 'Deposit', 'value': f'#{d.caution_id}', 'url': reverse('accommodation:ui_cautions_detail', args=[d.caution_id])},
            {'label': 'Amount', 'value': f'{d.montant} £'},
            {'label': 'Date', 'value': serialize_date(d.date_deduction)},
            {'label': 'Reason', 'value': d.motif, 'is_long': True},
        ],
        topbar_context='3. Bookings & Finance / Deductions',
    )


def ui_deductions_edit(request, id_deduction):
    d = get_object_or_404(Deduction, pk=id_deduction)
    return _render_edit(
        request,
        instance=d,
        page_title=f'Modifier : Déduction #{d.id_deduction}',
        field_specs=_deduction_field_specs(),
        success_url=reverse('accommodation:ui_deductions_detail', args=[d.id_deduction]),
        cancel_url=reverse('accommodation:ui_deductions_detail', args=[d.id_deduction]),
    )


def ui_deductions_delete(request, id_deduction):
    d = get_object_or_404(Deduction, pk=id_deduction)
    return _render_delete(
        request,
        instance=d,
        page_title=f'Supprimer : Déduction #{d.id_deduction}',
        object_label=str(d),
        cancel_url=reverse('accommodation:ui_deductions_detail', args=[d.id_deduction]),
        success_url=reverse('accommodation:ui_deductions_list'),
    )


def _remboursement_field_specs():
    return [
        {'name': 'caution', 'label': 'Deposit', 'type': 'fk', 'model': Caution, 'required': True, 'options': _fk_options(Caution.objects.order_by('-id_caution'))},
        {'name': 'montant', 'label': 'Amount (£)', 'type': 'decimal', 'required': True},
        {'name': 'reference', 'label': 'Reference', 'type': 'text', 'required': True},
        {'name': 'date_remboursement', 'label': 'Date', 'type': 'date', 'required': False, 'default': timezone.localdate().isoformat()},
    ]


def ui_remboursements_list(request):
    qs = Remboursement.objects.select_related('caution').order_by('-date_remboursement', '-id_remboursement')
    rows = []
    for r in qs:
        detail_url = reverse('accommodation:ui_remboursements_detail', args=[r.id_remboursement])
        rows.append({
            'cells': [{'value': r.reference, 'is_primary': True, 'url': detail_url}, {'value': f'Caution #{r.caution_id}'}, {'value': f'{r.montant} £'}, {'value': serialize_date(r.date_remboursement)}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_remboursements_edit', args=[r.id_remboursement]),
            'delete_url': reverse('accommodation:ui_remboursements_delete', args=[r.id_remboursement]),
        })
    return _render_list(
        request,
        page_title='Refunds',
        columns=['Reference', 'Deposit', 'Amount', 'Date'],
        rows=rows,
        create_url=reverse('accommodation:ui_remboursements_create'),
        create_label='New Refund',
        empty_message='No refunds recorded.',
        topbar_context='3. Bookings & Finance / Refunds',
    )


def ui_remboursements_create(request):
    specs = _apply_get_defaults(_remboursement_field_specs(), request, {'caution': 'caution'})
    return _render_create(
        request,
        page_title='New Refund',
        field_specs=specs,
        create_fn=lambda d: enregistrer_remboursement(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_cautions_detail', args=[o.caution_id]),
        cancel_url=reverse('accommodation:ui_remboursements_list'),
        success_message='Refund enregistré.',
    )


def ui_remboursements_detail(request, id_remboursement):
    r = get_object_or_404(Remboursement.objects.select_related('caution'), pk=id_remboursement)
    return _render_detail(
        request,
        page_title=f'Remboursement {r.reference}',
        back_url=reverse('accommodation:ui_remboursements_list'),
        edit_url=reverse('accommodation:ui_remboursements_edit', args=[r.id_remboursement]),
        delete_url=reverse('accommodation:ui_remboursements_delete', args=[r.id_remboursement]),
        fields=[
            {'label': 'Deposit', 'value': f'#{r.caution_id}', 'url': reverse('accommodation:ui_cautions_detail', args=[r.caution_id])},
            {'label': 'Reference', 'value': r.reference},
            {'label': 'Amount', 'value': f'{r.montant} £'},
            {'label': 'Date', 'value': serialize_date(r.date_remboursement)},
        ],
        topbar_context='3. Bookings & Finance / Refunds',
    )


def ui_remboursements_edit(request, id_remboursement):
    r = get_object_or_404(Remboursement, pk=id_remboursement)
    return _render_edit(
        request,
        instance=r,
        page_title=f'Modifier : Remboursement {r.reference}',
        field_specs=_remboursement_field_specs(),
        success_url=reverse('accommodation:ui_remboursements_detail', args=[r.id_remboursement]),
        cancel_url=reverse('accommodation:ui_remboursements_detail', args=[r.id_remboursement]),
        conflict_message='A refund with this reference already exists.',
    )


def ui_remboursements_delete(request, id_remboursement):
    r = get_object_or_404(Remboursement, pk=id_remboursement)
    return _render_delete(
        request,
        instance=r,
        page_title=f'Supprimer : Remboursement {r.reference}',
        object_label=str(r),
        cancel_url=reverse('accommodation:ui_remboursements_detail', args=[r.id_remboursement]),
        success_url=reverse('accommodation:ui_remboursements_list'),
    )


def _categorie_field_specs():
    return [
        {'name': 'libelle', 'label': 'Label', 'type': 'text', 'required': True},
        {'name': 'description', 'label': 'Description', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_categories_incident_list(request):
    qs = CategorieIncident.objects.order_by('libelle')
    rows = []
    for c in qs:
        detail_url = reverse('accommodation:ui_categories_incident_detail', args=[c.id_categorie])
        rows.append({
            'cells': [{'value': c.libelle, 'is_primary': True, 'url': detail_url}, {'value': c.description or '—'}, {'value': c.demandes.count()}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_categories_incident_edit', args=[c.id_categorie]),
            'delete_url': reverse('accommodation:ui_categories_incident_delete', args=[c.id_categorie]),
        })
    return _render_list(
        request,
        page_title="Incident Categories",
        columns=['Label', 'Description', 'Requests'],
        rows=rows,
        create_url=reverse('accommodation:ui_categories_incident_create'),
        create_label='New Category',
        empty_message="No incident categories.",
        topbar_context="4. Maintenance & Users / Incident Categories",
    )


def ui_categories_incident_create(request):
    return _render_create(
        request,
        page_title="New Incident Category",
        field_specs=_categorie_field_specs(),
        create_fn=lambda d: creer_categorie_incident(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_categories_incident_detail', args=[o.id_categorie]),
        cancel_url=reverse('accommodation:ui_categories_incident_list'),
        success_message="Incident category created.",
    )


def ui_categories_incident_detail(request, id_categorie):
    c = get_object_or_404(CategorieIncident, pk=id_categorie)
    return _render_detail(
        request,
        page_title=c.libelle,
        back_url=reverse('accommodation:ui_categories_incident_list'),
        edit_url=reverse('accommodation:ui_categories_incident_edit', args=[c.id_categorie]),
        delete_url=reverse('accommodation:ui_categories_incident_delete', args=[c.id_categorie]),
        fields=[
            {'label': 'ID', 'value': c.id_categorie},
            {'label': 'Label', 'value': c.libelle},
            {'label': 'Description', 'value': c.description, 'is_long': True},
        ],
        topbar_context="4. Maintenance & Users / Incident Categories",
    )


def ui_categories_incident_edit(request, id_categorie):
    c = get_object_or_404(CategorieIncident, pk=id_categorie)
    return _render_edit(
        request,
        instance=c,
        page_title=f'Modifier : {c.libelle}',
        field_specs=_categorie_field_specs(),
        success_url=reverse('accommodation:ui_categories_incident_detail', args=[c.id_categorie]),
        cancel_url=reverse('accommodation:ui_categories_incident_detail', args=[c.id_categorie]),
        conflict_message="An incident category with this label already exists.",
    )


def ui_categories_incident_delete(request, id_categorie):
    c = get_object_or_404(CategorieIncident, pk=id_categorie)
    return _render_delete(
        request,
        instance=c,
        page_title=f'Supprimer : {c.libelle}',
        object_label=c.libelle,
        object_details=[{'label': 'Linked requests', 'value': c.demandes.count()}],
        cancel_url=reverse('accommodation:ui_categories_incident_detail', args=[c.id_categorie]),
        success_url=reverse('accommodation:ui_categories_incident_list'),
    )


def _demande_field_specs(include_statut=False):
    specs = [
        {'name': 'etudiant', 'label': 'Student', 'type': 'fk', 'model': Etudiant, 'required': True, 'options': _fk_options(Etudiant.objects.order_by('nom', 'prenom'))},
        {'name': 'categorie', 'label': 'Category', 'type': 'fk', 'model': CategorieIncident, 'required': True, 'options': _fk_options(CategorieIncident.objects.order_by('libelle'))},
        {'name': 'unite_logement', 'label': 'Unit (optionnel)', 'type': 'fk', 'model': UniteLogement, 'required': False, 'options': _fk_options(UniteLogement.objects.order_by('numero'))},
        {'name': 'urgence', 'label': 'Urgency', 'type': 'select', 'required': True, 'default': 'normale', 'options': DemandeMaintenance.URGENCE_CHOICES},
        {'name': 'description', 'label': 'Description', 'type': 'textarea', 'required': True, 'full_width': True},
    ]
    if include_statut:
        specs.append({'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'options': DemandeMaintenance.STATUT_CHOICES})
        specs.append({'name': 'date_resolution', 'label': 'Resolution Date', 'type': 'datetime-local', 'required': False})
    return specs


def ui_demandes_maintenance_list(request):
    qs = DemandeMaintenance.objects.select_related('etudiant', 'categorie', 'unite_logement').order_by('-date_creation', '-id_demande')
    statut = request.GET.get('statut', '').strip()
    urgence = request.GET.get('urgence', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    if urgence:
        qs = qs.filter(urgence=urgence)
    rows = []
    for d in qs:
        detail_url = reverse('accommodation:ui_demandes_maintenance_detail', args=[d.id_demande])
        rows.append({
            'cells': [
                {'value': f'Demande #{d.id_demande}', 'is_primary': True, 'url': detail_url},
                {'value': str(d.etudiant)},
                {'value': d.categorie.libelle},
                {'value': d.get_urgence_display(), 'is_badge': True, 'badge_class': _badge_class(d.urgence)},
                {'value': d.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(d.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_demandes_maintenance_edit', args=[d.id_demande]),
            'delete_url': reverse('accommodation:ui_demandes_maintenance_delete', args=[d.id_demande]),
        })
    return _render_list(
        request,
        page_title='Maintenance Requests',
        columns=['Demande', 'Student', 'Category', 'Urgency', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_demandes_maintenance_create'),
        create_label='New Request',
        filters=[
            {'name': 'statut', 'label': 'Status', 'value': statut, 'options': DemandeMaintenance.STATUT_CHOICES},
            {'name': 'urgence', 'label': 'Urgency', 'value': urgence, 'options': DemandeMaintenance.URGENCE_CHOICES},
        ],
        empty_message='No maintenance requests.',
        topbar_context='4. Maintenance & Users / Demandes',
    )


def ui_demandes_maintenance_create(request):
    specs = _apply_get_defaults(_demande_field_specs(), request, {'etudiant': 'etudiant', 'unite_logement': 'unite'})
    return _render_create(
        request,
        page_title='New Maintenance Request',
        field_specs=specs,
        create_fn=lambda d: creer_demande_maintenance(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_demandes_maintenance_detail', args=[o.id_demande]),
        cancel_url=reverse('accommodation:ui_demandes_maintenance_list'),
        success_message='Maintenance request created.',
    )


def ui_demandes_maintenance_detail(request, id_demande):
    d = get_object_or_404(DemandeMaintenance.objects.select_related('etudiant', 'categorie', 'unite_logement'), pk=id_demande)
    interventions = d.interventions.select_related('technicien').order_by('-date_intervention', '-id_intervention')
    return _render_detail(
        request,
        page_title=f'Demande #{d.id_demande}',
        status_label=d.get_statut_display(),
        status_badge_class=_badge_class(d.statut),
        back_url=reverse('accommodation:ui_demandes_maintenance_list'),
        edit_url=reverse('accommodation:ui_demandes_maintenance_edit', args=[d.id_demande]),
        delete_url=reverse('accommodation:ui_demandes_maintenance_delete', args=[d.id_demande]),
        template_name='accommodation/bloc4/demande_detail.html',
        extra_context={'demande': d, 'techniciens': Technicien.objects.order_by('nom', 'prenom')},
        fields=[
            {'label': 'Student', 'value': str(d.etudiant), 'url': reverse('accommodation:ui_etudiants_detail', args=[d.etudiant_id])},
            {'label': 'Category', 'value': d.categorie.libelle, 'url': reverse('accommodation:ui_categories_incident_detail', args=[d.categorie_id])},
            {'label': 'Unit', 'value': str(d.unite_logement) if d.unite_logement else '—', 'url': reverse('accommodation:ui_unites_detail', args=[d.unite_logement_id]) if d.unite_logement_id else ''},
            {'label': 'Urgency', 'value': d.get_urgence_display(), 'is_badge': True, 'badge_class': _badge_class(d.urgence)},
            {'label': 'Status', 'value': d.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(d.statut)},
            {'label': 'Created At', 'value': serialize_datetime(d.date_creation)},
            {'label': 'Resolved At', 'value': serialize_datetime(d.date_resolution) or '—'},
            {'label': 'Description', 'value': d.description, 'is_long': True},
        ],
        related_sections=[
            {
                'title': 'Interventions',
                'columns': ['Date', 'Technician', 'Duration', 'Diagnostic', 'Work'],
                'has_actions': True,
                'rows': [
                    {
                        'cells': [
                            {'value': serialize_datetime(it.date_intervention)},
                            {'value': str(it.technicien) if it.technicien else 'Unassigned'},
                            {'value': f'{it.duree} min'},
                            {'value': it.diagnostic or '—'},
                            {'value': it.travail_effectue or '—'},
                        ],
                        'detail_url': reverse('accommodation:ui_interventions_detail', args=[it.id_intervention]),
                    }
                    for it in interventions
                ],
                'empty_message': 'No interventions recorded.',
            }
        ],
        topbar_context='4. Maintenance & Users / Demandes',
    )


def ui_demandes_ajouter_intervention(request, id_demande):
    d = get_object_or_404(DemandeMaintenance, pk=id_demande)
    if request.method == 'POST':
        try:
            tech_id = request.POST.get('id_technicien', '').strip()
            technicien = _resolve_fk(Technicien, tech_id, 'id_technicien', required=False) if tech_id else None
            duree = parse_non_negative_int(request.POST.get('duree', 0) or 0, 'duree')
            creer_intervention(
                demande=d,
                technicien=technicien,
                diagnostic=request.POST.get('diagnostic', ''),
                travail_effectue=request.POST.get('travail_effectue', ''),
                duree=duree,
                resoudre=parse_bool(request.POST.get('resoudre'), False),
            )
            messages.success(request, 'Intervention added to request.')
        except (_NotFoundError, ValidationError, ConflitMetierError) as exc:
            _flash_validation_error(request, exc)
    return redirect('accommodation:ui_demandes_maintenance_detail', id_demande=d.id_demande)


def ui_demandes_maintenance_edit(request, id_demande):
    d = get_object_or_404(DemandeMaintenance, pk=id_demande)
    return _render_edit(
        request,
        instance=d,
        page_title=f'Modifier : Demande #{d.id_demande}',
        field_specs=_demande_field_specs(include_statut=True),
        success_url=reverse('accommodation:ui_demandes_maintenance_detail', args=[d.id_demande]),
        cancel_url=reverse('accommodation:ui_demandes_maintenance_detail', args=[d.id_demande]),
    )


def ui_demandes_maintenance_delete(request, id_demande):
    d = get_object_or_404(DemandeMaintenance, pk=id_demande)
    return _render_delete(
        request,
        instance=d,
        page_title=f'Supprimer : Demande #{d.id_demande}',
        object_label=str(d),
        cancel_url=reverse('accommodation:ui_demandes_maintenance_detail', args=[d.id_demande]),
        success_url=reverse('accommodation:ui_demandes_maintenance_list'),
    )


def _technicien_field_specs():
    return [
        {'name': 'nom', 'label': 'Name', 'type': 'text', 'required': True},
        {'name': 'prenom', 'label': 'First Name', 'type': 'text', 'required': True},
        {'name': 'telephone', 'label': 'Phone', 'type': 'text', 'required': True},
        {'name': 'email', 'label': 'Email', 'type': 'email', 'required': True},
    ]


def ui_techniciens_list(request):
    qs = Technicien.objects.order_by('nom', 'prenom')
    rows = []
    for t in qs:
        detail_url = reverse('accommodation:ui_techniciens_detail', args=[t.id_technicien])
        rows.append({
            'cells': [{'value': f'{t.prenom} {t.nom}', 'is_primary': True, 'url': detail_url}, {'value': t.email}, {'value': t.telephone}, {'value': t.interventions.count()}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_techniciens_edit', args=[t.id_technicien]),
            'delete_url': reverse('accommodation:ui_techniciens_delete', args=[t.id_technicien]),
        })
    return _render_list(
        request,
        page_title='Technicians',
        columns=['Technician', 'Email', 'Phone', 'Interventions'],
        rows=rows,
        create_url=reverse('accommodation:ui_techniciens_create'),
        create_label='New Technician',
        empty_message='No technicians recorded.',
        topbar_context='4. Maintenance & Users / Technicians',
    )


def ui_techniciens_create(request):
    return _render_create(
        request,
        page_title='New Technician',
        field_specs=_technicien_field_specs(),
        create_fn=lambda d: creer_technicien(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_techniciens_detail', args=[o.id_technicien]),
        cancel_url=reverse('accommodation:ui_techniciens_list'),
        success_message='Technician created.',
    )


def ui_techniciens_detail(request, id_technicien):
    t = get_object_or_404(Technicien, pk=id_technicien)
    personnel_lie = Personnel.objects.filter(technicien=t).first()
    interventions = t.interventions.select_related('demande').order_by('-date_intervention')
    return _render_detail(
        request,
        page_title=f'{t.prenom} {t.nom}',
        back_url=reverse('accommodation:ui_techniciens_list'),
        edit_url=reverse('accommodation:ui_techniciens_edit', args=[t.id_technicien]),
        delete_url=reverse('accommodation:ui_techniciens_delete', args=[t.id_technicien]),
        template_name='accommodation/bloc4/technicien_detail.html',
        extra_context={'technicien': t, 'personnel_lie': personnel_lie},
        fields=[
            {'label': 'Name', 'value': t.nom},
            {'label': 'First Name', 'value': t.prenom},
            {'label': 'Phone', 'value': t.telephone},
            {'label': 'Email', 'value': t.email},
        ],
        related_sections=[
            {
                'title': 'Assigned Interventions',
                'columns': ['Demande', 'Date', 'Duration', 'Work'],
                'has_actions': True,
                'rows': [{'cells': [{'value': f'#{it.demande_id}'}, {'value': serialize_datetime(it.date_intervention)}, {'value': f'{it.duree} min'}, {'value': it.travail_effectue or '—'}], 'detail_url': reverse('accommodation:ui_interventions_detail', args=[it.id_intervention])} for it in interventions],
                'empty_message': 'No assigned interventions.',
            }
        ],
        topbar_context='4. Maintenance & Users / Technicians',
    )


def ui_techniciens_edit(request, id_technicien):
    t = get_object_or_404(Technicien, pk=id_technicien)
    return _render_edit(
        request,
        instance=t,
        page_title=f'Modifier : {t.prenom} {t.nom}',
        field_specs=_technicien_field_specs(),
        success_url=reverse('accommodation:ui_techniciens_detail', args=[t.id_technicien]),
        cancel_url=reverse('accommodation:ui_techniciens_detail', args=[t.id_technicien]),
        conflict_message='A technician with this email already exists.',
    )


def ui_techniciens_delete(request, id_technicien):
    t = get_object_or_404(Technicien, pk=id_technicien)
    return _render_delete(
        request,
        instance=t,
        page_title=f'Supprimer : {t.prenom} {t.nom}',
        object_label=str(t),
        cancel_url=reverse('accommodation:ui_techniciens_detail', args=[t.id_technicien]),
        success_url=reverse('accommodation:ui_techniciens_list'),
    )


def _intervention_field_specs():
    return [
        {'name': 'demande', 'label': 'Demande', 'type': 'fk', 'model': DemandeMaintenance, 'required': True, 'options': _fk_options(DemandeMaintenance.objects.order_by('-id_demande'))},
        {'name': 'technicien', 'label': 'Technician', 'type': 'fk', 'model': Technicien, 'required': False, 'options': _fk_options(Technicien.objects.order_by('nom', 'prenom'))},
        {'name': 'date_intervention', 'label': 'Date', 'type': 'datetime-local', 'required': False},
        {'name': 'duree', 'label': 'Duration (min)', 'type': 'number', 'number_mode': 'non_negative', 'required': False, 'default': '0'},
        {'name': 'diagnostic', 'label': 'Diagnostic', 'type': 'textarea', 'required': False, 'full_width': True},
        {'name': 'travail_effectue', 'label': 'Work Performed', 'type': 'textarea', 'required': False, 'full_width': True},
        {'name': 'observations', 'label': 'Observations', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_interventions_list(request):
    qs = Intervention.objects.select_related('demande', 'technicien').order_by('-date_intervention', '-id_intervention')
    rows = []
    for it in qs:
        detail_url = reverse('accommodation:ui_interventions_detail', args=[it.id_intervention])
        rows.append({
            'cells': [{'value': f'#{it.id_intervention}', 'is_primary': True, 'url': detail_url}, {'value': f'Demande #{it.demande_id}'}, {'value': str(it.technicien) if it.technicien else 'Unassigned'}, {'value': serialize_datetime(it.date_intervention)}, {'value': f'{it.duree} min'}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_interventions_edit', args=[it.id_intervention]),
            'delete_url': reverse('accommodation:ui_interventions_delete', args=[it.id_intervention]),
        })
    return _render_list(
        request,
        page_title='Interventions',
        columns=['ID', 'Demande', 'Technician', 'Date', 'Duration'],
        rows=rows,
        create_url=reverse('accommodation:ui_interventions_create'),
        create_label='New Intervention',
        empty_message='No interventions recorded.',
        topbar_context='4. Maintenance & Users / Interventions',
    )


def ui_interventions_create(request):
    specs = _apply_get_defaults(_intervention_field_specs(), request, {'demande': 'demande', 'technicien': 'technicien'})
    return _render_create(
        request,
        page_title='New Intervention',
        field_specs=specs,
        create_fn=lambda d: creer_intervention(
            demande=d['demande'],
            technicien=d.get('technicien'),
            date_intervention=d.get('date_intervention'),
            diagnostic=d.get('diagnostic', ''),
            travail_effectue=d.get('travail_effectue', ''),
            duree=d.get('duree') or 0,
            observations=d.get('observations', ''),
        ),
        success_url_fn=lambda o: reverse('accommodation:ui_interventions_detail', args=[o.id_intervention]),
        cancel_url=reverse('accommodation:ui_interventions_list'),
        success_message='Intervention created.',
    )


def ui_interventions_detail(request, id_intervention):
    it = get_object_or_404(Intervention.objects.select_related('demande', 'technicien'), pk=id_intervention)
    return _render_detail(
        request,
        page_title=f'Intervention #{it.id_intervention}',
        back_url=reverse('accommodation:ui_interventions_list'),
        edit_url=reverse('accommodation:ui_interventions_edit', args=[it.id_intervention]),
        delete_url=reverse('accommodation:ui_interventions_delete', args=[it.id_intervention]),
        fields=[
            {'label': 'Demande', 'value': f'#{it.demande_id}', 'url': reverse('accommodation:ui_demandes_maintenance_detail', args=[it.demande_id])},
            {'label': 'Technician', 'value': str(it.technicien) if it.technicien else 'Unassigned', 'url': reverse('accommodation:ui_techniciens_detail', args=[it.technicien_id]) if it.technicien_id else ''},
            {'label': 'Date', 'value': serialize_datetime(it.date_intervention)},
            {'label': 'Duration', 'value': f'{it.duree} min'},
            {'label': 'Diagnostic', 'value': it.diagnostic, 'is_long': True},
            {'label': 'Work Performed', 'value': it.travail_effectue, 'is_long': True},
            {'label': 'Observations', 'value': it.observations, 'is_long': True},
        ],
        topbar_context='4. Maintenance & Users / Interventions',
    )


def ui_interventions_edit(request, id_intervention):
    it = get_object_or_404(Intervention, pk=id_intervention)
    return _render_edit(
        request,
        instance=it,
        page_title=f'Modifier : Intervention #{it.id_intervention}',
        field_specs=_intervention_field_specs(),
        success_url=reverse('accommodation:ui_interventions_detail', args=[it.id_intervention]),
        cancel_url=reverse('accommodation:ui_interventions_detail', args=[it.id_intervention]),
    )


def ui_interventions_delete(request, id_intervention):
    it = get_object_or_404(Intervention, pk=id_intervention)
    return _render_delete(
        request,
        instance=it,
        page_title=f'Supprimer : Intervention #{it.id_intervention}',
        object_label=str(it),
        cancel_url=reverse('accommodation:ui_interventions_detail', args=[it.id_intervention]),
        success_url=reverse('accommodation:ui_interventions_list'),
    )


def _reclamation_field_specs():
    return [
        {'name': 'etudiant', 'label': 'Student', 'type': 'fk', 'model': Etudiant, 'required': True, 'options': _fk_options(Etudiant.objects.order_by('nom', 'prenom'))},
        {'name': 'objet', 'label': 'Subject', 'type': 'text', 'required': True},
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'ouverte', 'options': Reclamation.STATUT_CHOICES},
        {'name': 'description', 'label': 'Description', 'type': 'textarea', 'required': True, 'full_width': True},
        {'name': 'reponse', 'label': 'Response', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_reclamations_list(request):
    qs = Reclamation.objects.select_related('etudiant').order_by('-date_creation', '-id_reclamation')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for r in qs:
        detail_url = reverse('accommodation:ui_reclamations_detail', args=[r.id_reclamation])
        rows.append({
            'cells': [{'value': r.objet, 'is_primary': True, 'url': detail_url}, {'value': str(r.etudiant)}, {'value': serialize_datetime(r.date_creation)}, {'value': r.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(r.statut)}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_reclamations_edit', args=[r.id_reclamation]),
            'delete_url': reverse('accommodation:ui_reclamations_delete', args=[r.id_reclamation]),
        })
    return _render_list(
        request,
        page_title='Complaints',
        columns=['Subject', 'Student', 'Date', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_reclamations_create'),
        create_label='New Complaint',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Reclamation.STATUT_CHOICES}],
        empty_message='No complaints recorded.',
        topbar_context='4. Maintenance & Users / Complaints',
    )


def ui_reclamations_create(request):
    specs = _apply_get_defaults(_reclamation_field_specs(), request, {'etudiant': 'etudiant'})
    return _render_create(
        request,
        page_title='New Complaint',
        field_specs=specs,
        create_fn=lambda d: creer_reclamation(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_reclamations_detail', args=[o.id_reclamation]),
        cancel_url=reverse('accommodation:ui_reclamations_list'),
        success_message='Complaint créée.',
    )


def ui_reclamations_detail(request, id_reclamation):
    r = get_object_or_404(Reclamation.objects.select_related('etudiant'), pk=id_reclamation)
    return _render_detail(
        request,
        page_title=r.objet,
        status_label=r.get_statut_display(),
        status_badge_class=_badge_class(r.statut),
        back_url=reverse('accommodation:ui_reclamations_list'),
        edit_url=reverse('accommodation:ui_reclamations_edit', args=[r.id_reclamation]),
        delete_url=reverse('accommodation:ui_reclamations_delete', args=[r.id_reclamation]),
        fields=[
            {'label': 'Student', 'value': str(r.etudiant), 'url': reverse('accommodation:ui_etudiants_detail', args=[r.etudiant_id])},
            {'label': 'Date', 'value': serialize_datetime(r.date_creation)},
            {'label': 'Status', 'value': r.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(r.statut)},
            {'label': 'Description', 'value': r.description, 'is_long': True},
            {'label': 'Response', 'value': r.reponse, 'is_long': True},
        ],
        topbar_context='4. Maintenance & Users / Complaints',
    )


def ui_reclamations_edit(request, id_reclamation):
    r = get_object_or_404(Reclamation, pk=id_reclamation)
    return _render_edit(
        request,
        instance=r,
        page_title=f'Modifier : Réclamation #{r.id_reclamation}',
        field_specs=_reclamation_field_specs(),
        success_url=reverse('accommodation:ui_reclamations_detail', args=[r.id_reclamation]),
        cancel_url=reverse('accommodation:ui_reclamations_detail', args=[r.id_reclamation]),
    )


def ui_reclamations_delete(request, id_reclamation):
    r = get_object_or_404(Reclamation, pk=id_reclamation)
    return _render_delete(
        request,
        instance=r,
        page_title=f'Supprimer : Réclamation #{r.id_reclamation}',
        object_label=str(r),
        cancel_url=reverse('accommodation:ui_reclamations_detail', args=[r.id_reclamation]),
        success_url=reverse('accommodation:ui_reclamations_list'),
    )


def _role_field_specs():
    return [
        {'name': 'nom_role', 'label': 'Role Name', 'type': 'text', 'required': True},
        {'name': 'description', 'label': 'Description', 'type': 'textarea', 'required': False, 'full_width': True},
    ]


def ui_roles_list(request):
    qs = Role.objects.order_by('nom_role')
    rows = []
    for r in qs:
        detail_url = reverse('accommodation:ui_roles_detail', args=[r.id_role])
        rows.append({
            'cells': [{'value': r.nom_role, 'is_primary': True, 'url': detail_url}, {'value': r.description or '—'}, {'value': r.utilisateurs.count()}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_roles_edit', args=[r.id_role]),
            'delete_url': reverse('accommodation:ui_roles_delete', args=[r.id_role]),
        })
    return _render_list(
        request,
        page_title='Roles',
        columns=['Role', 'Description', 'User Accounts'],
        rows=rows,
        create_url=reverse('accommodation:ui_roles_create'),
        create_label='New Role',
        empty_message='No roles recorded.',
        topbar_context='4. Maintenance & Users / Rôles',
    )


def ui_roles_create(request):
    return _render_create(
        request,
        page_title='New Role',
        field_specs=_role_field_specs(),
        create_fn=lambda d: creer_role(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_roles_detail', args=[o.id_role]),
        cancel_url=reverse('accommodation:ui_roles_list'),
        success_message='Role created.',
    )


def ui_roles_detail(request, id_role):
    r = get_object_or_404(Role, pk=id_role)
    return _render_detail(
        request,
        page_title=r.nom_role,
        back_url=reverse('accommodation:ui_roles_list'),
        edit_url=reverse('accommodation:ui_roles_edit', args=[r.id_role]),
        delete_url=reverse('accommodation:ui_roles_delete', args=[r.id_role]),
        fields=[
            {'label': 'ID', 'value': r.id_role},
            {'label': 'Role Name', 'value': r.nom_role},
            {'label': 'Description', 'value': r.description, 'is_long': True},
        ],
        topbar_context='4. Maintenance & Users / Rôles',
    )


def ui_roles_edit(request, id_role):
    r = get_object_or_404(Role, pk=id_role)
    return _render_edit(
        request,
        instance=r,
        page_title=f'Modifier : {r.nom_role}',
        field_specs=_role_field_specs(),
        success_url=reverse('accommodation:ui_roles_detail', args=[r.id_role]),
        cancel_url=reverse('accommodation:ui_roles_detail', args=[r.id_role]),
        conflict_message='A role with this name already exists.',
    )


def ui_roles_delete(request, id_role):
    r = get_object_or_404(Role, pk=id_role)
    return _render_delete(
        request,
        instance=r,
        page_title=f'Supprimer : {r.nom_role}',
        object_label=r.nom_role,
        object_details=[{'label': 'Linked users', 'value': r.utilisateurs.count()}],
        cancel_url=reverse('accommodation:ui_roles_detail', args=[r.id_role]),
        success_url=reverse('accommodation:ui_roles_list'),
    )


def _utilisateur_field_specs(is_edit=False):
    return [
        {'name': 'role', 'label': 'Role', 'type': 'fk', 'model': Role, 'required': True, 'options': _fk_options(Role.objects.order_by('nom_role'))},
        {'name': 'email', 'label': 'Email', 'type': 'email', 'required': True},
        {
            'name': 'mot_de_passe',
            'label': 'Password',
            'type': 'password',
            'required': not is_edit,
            'help_text': 'Leave blank to keep the current password.' if is_edit else 'Password is hashed before saving.',
        },
        {'name': 'statut', 'label': 'Status', 'type': 'select', 'required': True, 'default': 'actif', 'options': Utilisateur.STATUT_CHOICES},
    ]


def ui_utilisateurs_list(request):
    qs = Utilisateur.objects.select_related('role').order_by('email')
    statut = request.GET.get('statut', '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    rows = []
    for u in qs:
        detail_url = reverse('accommodation:ui_utilisateurs_detail', args=[u.id_utilisateur])
        rows.append({
            'cells': [
                {'value': u.email, 'is_primary': True, 'url': detail_url},
                {'value': u.role.nom_role},
                {'value': serialize_datetime(u.date_creation)},
                {'value': u.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(u.statut)},
            ],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_utilisateurs_edit', args=[u.id_utilisateur]),
            'delete_url': reverse('accommodation:ui_utilisateurs_delete', args=[u.id_utilisateur]),
        })
    return _render_list(
        request,
        page_title='User Accounts',
        columns=['Email', 'Role', 'Created', 'Status'],
        rows=rows,
        create_url=reverse('accommodation:ui_utilisateurs_create'),
        create_label='New User Account',
        filters=[{'name': 'statut', 'label': 'Status', 'value': statut, 'options': Utilisateur.STATUT_CHOICES}],
        empty_message='No user accounts recorded.',
        topbar_context='4. Maintenance & Users / Utilisateurs',
    )


def ui_utilisateurs_create(request):
    return _render_create(
        request,
        page_title='New User Account',
        field_specs=_utilisateur_field_specs(is_edit=False),
        create_fn=lambda d: creer_utilisateur(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_utilisateurs_detail', args=[o.id_utilisateur]),
        cancel_url=reverse('accommodation:ui_utilisateurs_list'),
        success_message='User account created with hashed password.',
    )


def ui_utilisateurs_detail(request, id_utilisateur):
    u = get_object_or_404(Utilisateur.objects.select_related('role'), pk=id_utilisateur)
    return _render_detail(
        request,
        page_title=u.email,
        status_label=u.get_statut_display(),
        status_badge_class=_badge_class(u.statut),
        back_url=reverse('accommodation:ui_utilisateurs_list'),
        edit_url=reverse('accommodation:ui_utilisateurs_edit', args=[u.id_utilisateur]),
        delete_url=reverse('accommodation:ui_utilisateurs_delete', args=[u.id_utilisateur]),
        fields=[
            {'label': 'ID', 'value': u.id_utilisateur},
            {'label': 'Email', 'value': u.email},
            {'label': 'Role', 'value': u.role.nom_role, 'url': reverse('accommodation:ui_roles_detail', args=[u.role_id])},
            {'label': 'Creation Date', 'value': serialize_datetime(u.date_creation)},
            {'label': 'Status', 'value': u.get_statut_display(), 'is_badge': True, 'badge_class': _badge_class(u.statut)},
        ],
        topbar_context='4. Maintenance & Users / Utilisateurs',
    )


def ui_utilisateurs_edit(request, id_utilisateur):
    u = get_object_or_404(Utilisateur, pk=id_utilisateur)
    return _render_edit(
        request,
        instance=u,
        page_title=f'Modifier : {u.email}',
        field_specs=_utilisateur_field_specs(is_edit=True),
        success_url=reverse('accommodation:ui_utilisateurs_detail', args=[u.id_utilisateur]),
        cancel_url=reverse('accommodation:ui_utilisateurs_detail', args=[u.id_utilisateur]),
        conflict_message='A user with this email already exists.',
    )


def ui_utilisateurs_delete(request, id_utilisateur):
    u = get_object_or_404(Utilisateur, pk=id_utilisateur)
    return _render_delete(
        request,
        instance=u,
        page_title=f'Supprimer : {u.email}',
        object_label=u.email,
        cancel_url=reverse('accommodation:ui_utilisateurs_detail', args=[u.id_utilisateur]),
        success_url=reverse('accommodation:ui_utilisateurs_list'),
    )


def _personnel_field_specs():
    return [
        {'name': 'nom', 'label': 'Name', 'type': 'text', 'required': True},
        {'name': 'prenom', 'label': 'First Name', 'type': 'text', 'required': True},
        {'name': 'fonction', 'label': 'Position', 'type': 'text', 'required': True},
        {'name': 'telephone', 'label': 'Phone', 'type': 'text', 'required': True},
        {'name': 'email', 'label': 'Email', 'type': 'email', 'required': True},
        {'name': 'utilisateur', 'label': 'User Account (optional)', 'type': 'fk', 'model': Utilisateur, 'required': False, 'options': _fk_options(Utilisateur.objects.order_by('email'))},
        {'name': 'technicien', 'label': 'Technician Profile (optional)', 'type': 'fk', 'model': Technicien, 'required': False, 'options': _fk_options(Technicien.objects.order_by('nom', 'prenom'))},
    ]


def ui_personnel_list(request):
    qs = Personnel.objects.select_related('utilisateur', 'technicien').order_by('nom', 'prenom')
    rows = []
    for p in qs:
        detail_url = reverse('accommodation:ui_personnel_detail', args=[p.id_personnel])
        rows.append({
            'cells': [{'value': f'{p.prenom} {p.nom}', 'is_primary': True, 'url': detail_url}, {'value': p.fonction}, {'value': p.email}, {'value': p.utilisateur.email if p.utilisateur else '—'}],
            'detail_url': detail_url,
            'edit_url': reverse('accommodation:ui_personnel_edit', args=[p.id_personnel]),
            'delete_url': reverse('accommodation:ui_personnel_delete', args=[p.id_personnel]),
        })
    return _render_list(
        request,
        page_title='Staff',
        columns=['Staff Member', 'Position', 'Email', 'Account'],
        rows=rows,
        create_url=reverse('accommodation:ui_personnel_create'),
        create_label='New Staff',
        empty_message='No staff members recorded.',
        topbar_context='4. Maintenance & Users / Personnel',
    )


def ui_personnel_create(request):
    return _render_create(
        request,
        page_title='New Staff Member',
        field_specs=_personnel_field_specs(),
        create_fn=lambda d: creer_personnel(**d),
        success_url_fn=lambda o: reverse('accommodation:ui_personnel_detail', args=[o.id_personnel]),
        cancel_url=reverse('accommodation:ui_personnel_list'),
        success_message='Staff member created.',
    )


def ui_personnel_detail(request, id_personnel):
    p = get_object_or_404(Personnel.objects.select_related('utilisateur', 'technicien'), pk=id_personnel)
    return _render_detail(
        request,
        page_title=f'{p.prenom} {p.nom}',
        page_subtitle=p.fonction,
        back_url=reverse('accommodation:ui_personnel_list'),
        edit_url=reverse('accommodation:ui_personnel_edit', args=[p.id_personnel]),
        delete_url=reverse('accommodation:ui_personnel_delete', args=[p.id_personnel]),
        fields=[
            {'label': 'Name', 'value': p.nom},
            {'label': 'First Name', 'value': p.prenom},
            {'label': 'Position', 'value': p.fonction},
            {'label': 'Phone', 'value': p.telephone},
            {'label': 'Email', 'value': p.email},
            {'label': 'User Account', 'value': p.utilisateur.email if p.utilisateur else '—', 'url': reverse('accommodation:ui_utilisateurs_detail', args=[p.utilisateur_id]) if p.utilisateur_id else ''},
            {'label': 'Technician', 'value': str(p.technicien) if p.technicien else '—', 'url': reverse('accommodation:ui_techniciens_detail', args=[p.technicien_id]) if p.technicien_id else ''},
        ],
        topbar_context='4. Maintenance & Users / Personnel',
    )


def ui_personnel_edit(request, id_personnel):
    p = get_object_or_404(Personnel, pk=id_personnel)
    return _render_edit(
        request,
        instance=p,
        page_title=f'Modifier : {p.prenom} {p.nom}',
        field_specs=_personnel_field_specs(),
        success_url=reverse('accommodation:ui_personnel_detail', args=[p.id_personnel]),
        cancel_url=reverse('accommodation:ui_personnel_detail', args=[p.id_personnel]),
        conflict_message='A staff member with this email, user account, or technician already exists.',
    )


def ui_personnel_delete(request, id_personnel):
    p = get_object_or_404(Personnel, pk=id_personnel)
    return _render_delete(
        request,
        instance=p,
        page_title=f'Supprimer : {p.prenom} {p.nom}',
        object_label=str(p),
        cancel_url=reverse('accommodation:ui_personnel_detail', args=[p.id_personnel]),
        success_url=reverse('accommodation:ui_personnel_list'),
    )
