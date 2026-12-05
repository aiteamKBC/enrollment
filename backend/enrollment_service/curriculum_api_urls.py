"""Enrolment-only API surface. Study/delivery endpoints remain in LMS."""
from django.urls import path
from curriculum_api import views
from system_audit.performance import performance_record

urlpatterns = [
    path('performance/record/', performance_record, name='enrolment-performance-record'),
    path('curriculum/free-programmes/<str:programme_id>/modules/', views.curriculum_free_programme_modules, name='curriculum-free-programme-modules'),
    path('curriculum/cohorts/', views.curriculum_cohort_collection, name='curriculum-cohort-collection'),
    path('curriculum/cohorts/<str:identifier>/', views.curriculum_cohort_detail, name='curriculum-cohort-detail'),
]
