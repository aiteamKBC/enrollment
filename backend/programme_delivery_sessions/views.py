from django.http import JsonResponse
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache
from enrolment_api.programme_catalog import catalog_access, find
from programme_suitability.catalog_models import CatalogDelivery
from .service import get_schedule


@never_cache
@catalog_access
@require_GET
def delivery_schedule(request,programme_id,delivery_id):
    delivery = find(CatalogDelivery.objects.filter(module__programme_id=programme_id).select_related('module','group__cohort'),delivery_id)
    return JsonResponse(get_schedule(delivery))
