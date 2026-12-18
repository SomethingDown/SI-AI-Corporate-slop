# Notice

This project is completely made with AI, corporate slop.

# London Student Housing Management System 

Single Django project (`config`) and single app (`accommodation`) implementing the 4 blocks from the specification (36 entities + `ReglementFacture`, 39 associations, 14 business rules) using built-in Django tools only (SQLite, ORM, migrations, admin, HTML templates, `JsonResponse`, test runner).

## Tech Stack

| Component | Value |
| :-- | :-- |
| Python | 3.14.4 |
| Django | 6.1.2 |
| Database | SQLite (`db.sqlite3`) |
| Language | `en-us` |
| Time Zone | `Europe/London` |
| Web UI | Django HTML templates and local CSS (`static/style.css`) |
| JSON API | `JsonResponse` endpoints under `/api/` |
| Admin Panel | Django Admin under `/admin/` |
| Password Hashing | `django.contrib.auth.hashers.make_password` / `check_password` |

## Default Admin Account

| Field | Value |
| :-- | :-- |
| Username | `admin` |
| Password | `Admin1234!` |
| Email | `admin@housing.london` |
| Web Login | `/connexion/` |
| Admin Panel | `/admin/` |

## Project Structure

| Path | Role |
| :-- | :-- |
| `manage.py` | Django CLI entry point |
| `config/settings.py` | Django settings (templates, static, SQLite, auth) |
| `config/urls.py` | Root URL config (`admin/` and `accommodation.urls`) |
| `accommodation/models.py` | 36 MCD entities and `ReglementFacture` associative model |
| `accommodation/tools.py` | Pure helper functions (date, JSON, int, bool, decimal parsing, serialization) |
| `accommodation/services.py` | Transactional business logic enforcing the 14 rules, conflict handling, deposit/invoice status sync, password hashing |
| `accommodation/views.py` | English web UI views and JSON API views |
| `accommodation/urls.py` | Web routes (`/`, `/connexion/`, `/deconnexion/`, `/ui/...`) and API routes (`/api/...`) |
| `accommodation/admin.py` | Registers all 37 model classes in Django Admin |
| `accommodation/tests.py` | 37 tests covering models, constraints, hashing, 14 rules, JSON API, auth, registration, and web platform |
| `templates/base.html` | Main English layout with sidebar grouped by the 4 blocks |
| `templates/accommodation/` | Reusable templates (`dashboard.html`, `login.html`, `resource_*.html`) and specialized block views (`bloc1/`–`bloc4/`) |
| `static/style.css` | Local stylesheet with no external dependencies |

## Web Platform Routes

| Area | URL Prefix | Features |
| :-- | :-- | :-- |
| Dashboard | `/` | KPI cards, 4-block metrics, quick actions |
| Authentication | `/connexion/`, `/register/`, `/account/`, `/deconnexion/` | Sign in, register (standard user account), redirect to portal, and sign out |
| Student Portal | `/portal/`, `/portal/housing/`, `/portal/applications/`, `/portal/contracts/`, `/portal/support/`, `/portal/profile/` | Student dashboard, browse available units, complete own profile, submit applications, view contracts/invoices/deposits, submit maintenance requests and complaints |
| Block 1: Property | `/ui/residences/`, `/ui/batiments/`, `/ui/etages/`, `/ui/types-logement/`, `/ui/equipements/`, `/ui/unites/`, `/ui/tarifs/`, `/ui/periodes-indisponibilite/`, `/ui/historiques-statut/` | Full CRUD (`HistoriqueStatut` read-only) and unit status change logging |
| Block 2: Students & Applications | `/ui/universites/`, `/ui/etudiants/`, `/ui/contacts-urgence/`, `/ui/garants/`, `/ui/candidatures/`, `/ui/preferences/`, `/ui/documents/` | Full CRUD, student profile, application status update, quick document verification |
| Block 3: Bookings & Finance | `/ui/offres/`, `/ui/reservations/`, `/ui/contrats/`, `/ui/inspections/`, `/ui/elements-inventaire/`, `/ui/verifications-location/`, `/ui/echeances/`, `/ui/factures/`, `/ui/paiements/`, `/ui/reglements-factures/`, `/ui/cautions/`, `/ui/deductions/`, `/ui/remboursements/` | Full CRUD, offer acceptance, contract creation, occupant capacity checks, installment generation, invoicing, payment allocation, deposit balances |
| Block 4: Maintenance & Users | `/ui/maintenance/categories/`, `/ui/maintenance/demandes/`, `/ui/maintenance/techniciens/`, `/ui/maintenance/interventions/`, `/ui/reclamations/`, `/ui/roles/`, `/ui/utilisateurs/`, `/ui/personnel/` | Full CRUD, intervention creation with optional resolve, hashed hidden passwords on user accounts |
| JSON API | `/api/` | 86 JSON routes (`GET`, `POST`, `PATCH`, `DELETE`) |
| Database Tools | `/ui/database/`, `/ui/database/populate/`, `/ui/database/reset/` | Admin-only page to inspect row counts across all 37 models, populate sample test data, and reset accommodation records (preserving login accounts) |
| Django Admin | `/admin/` | Full database management for all 37 models |

## Commands

| Action | Command |
| :-- | :-- |
| System check | `python manage.py check` |
| Migration check | `python manage.py makemigrations --check --dry-run` |
| Apply migrations | `python manage.py migrate` |
| Run all 35 tests | `python manage.py test -v 2` |
| Start local server | `python manage.py runserver` |
