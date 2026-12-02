from django.db import DatabaseError, connection
from django.db.migrations.exceptions import InconsistentMigrationHistory
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.identity import views as identity
from apps.operations import administration, counts, distribution, procurement, views as operations
from apps.operations.command_report import command_report
from apps.organization.views import locations


@never_cache
@require_GET
def health(request):
    return JsonResponse({'status': 'ok', 'stage': 'development-foundation'})


@never_cache
@require_GET
def readiness(request):
    try:
        executor = MigrationExecutor(connection)
        executor.loader.check_consistent_history(connection)
        ready = not executor.migration_plan(executor.loader.graph.leaf_nodes())
    except (DatabaseError, InconsistentMigrationHistory, OSError):
        ready = False
    if not ready:
        return JsonResponse({'status': 'unavailable'}, status=503)
    return JsonResponse({'status': 'ready'})


urlpatterns = [
    path('healthz/', health),
    path('readyz/', readiness),
    path('api/v1/session/', identity.session),
    path('api/v1/session/sign-in/', identity.sign_in),
    path('api/v1/session/sign-out/', identity.sign_out),
    path('api/v1/locations/', locations),
    path('api/v1/locations/<uuid:location_id>/', locations),
]

urlpatterns += [
    path("api/v1/inventory/", operations.inventory),
    path("api/v1/catalog/medicines/", operations.create_medicine),
    path("api/v1/ledger/", operations.ledger),
    path("api/v1/receipts/", operations.receipt),
    path("api/v1/patients/", operations.patients),
    path("api/v1/patients/register/", operations.register_patient),
    path("api/v1/dispense/", operations.dispense),
    path("api/v1/dispenses/", operations.dispenses),
    path("api/v1/dispenses/<uuid:dispense_id>/return/", operations.return_dispense),
    path("api/v1/requests/", distribution.requests),
    path("api/v1/requests/submit/", distribution.new_request),
    path("api/v1/requests/<uuid:request_id>/sourcing/", distribution.sourcing),
    path("api/v1/requests/<uuid:request_id>/transition/", distribution.transition),
    path("api/v1/alerts/", operations.alerts),
    path("api/v1/alerts/<uuid:alert_id>/acknowledge/", operations.acknowledge),
    path("api/v1/reports/", operations.reports),
    path("api/v1/reports/stock.csv", operations.reports, {"export": True}),
    path("api/v1/reports/command/", command_report),
    path("api/v1/reports/command.csv", command_report, {"export": True}),
    path("api/v1/audit/", operations.audit),
]

urlpatterns += [
    path("api/v1/procurement/", procurement.overview),
    path("api/v1/procurement/bids/", procurement.bid_register),
    path("api/v1/procurement/tenders/", procurement.create_tender),
    path("api/v1/procurement/tenders/<uuid:tender_id>/bids/", procurement.record_bid),
    path("api/v1/procurement/tenders/<uuid:tender_id>/transition/", procurement.tender_transition),
    path("api/v1/vendor/", procurement.vendor_portal),
    path("api/v1/vendor/bids/", procurement.bid_register, {"vendor_view": True}),
    path("api/v1/vendor/orders/<uuid:order_id>/deliveries/", procurement.submit_delivery),
    path("api/v1/procurement/deliveries/<uuid:delivery_id>/verify/", procurement.verify_delivery),
]

urlpatterns += [
    path("api/v1/administration/", administration.directory),
    path("api/v1/administration/locations/", administration.create_location),
    path("api/v1/administration/deactivate/", administration.deactivate_employee),
    path("api/v1/quality/segregate/", operations.quality_action),
    path("api/v1/quality/recall/", operations.recall_batch),
    path("api/v1/counts/", counts.counts),
    path("api/v1/counts/submit/", counts.submit_count),
    path("api/v1/counts/<uuid:count_id>/decide/", counts.decide_count),
]
