from datetime import date, datetime, time, timedelta, timezone as datetime_timezone
import math
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.http import JsonResponse

from implementation.astronomy.event_service import get_events_for_location
from implementation.astronomy.models import EventType, ProviderError
from implementation.astronomy.providers.open_meteo import geocode_zip

from .models import Location, SavedEvent


def _error(status, code, message):
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


def _date(value, default):
    if not value:
        return default
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Use YYYY-MM-DD or an ISO 8601 timestamp with a timezone.") from exc
    if parsed.tzinfo is None:
        raise ValueError("Timestamps must include Z or a UTC offset, such as -07:00.")
    return parsed.astimezone(datetime_timezone.utc)


def _boundary(value, end=False):
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, time.max if end else time.min, tzinfo=datetime_timezone.utc)


def _location(request):
    location_id = request.GET.get("location_id", "").strip()
    if location_id:
        if not request.user.is_authenticated:
            raise LookupError
        if not location_id.isdigit():
            raise LookupError
        location = Location.objects.filter(owner=request.user, pk=location_id).first()
        if not location:
            raise LookupError
        return location
    if "latitude" in request.GET or "longitude" in request.GET:
        try:
            latitude = float(request.GET.get("latitude", ""))
            longitude = float(request.GET.get("longitude", ""))
        except ValueError as exc:
            raise ValueError("Enter both latitude and longitude as decimal numbers.") from exc
        if not math.isfinite(latitude) or not -90 <= latitude <= 90:
            raise ValueError("Latitude must be between -90 and 90 degrees.")
        if not math.isfinite(longitude) or not -180 <= longitude <= 180:
            raise ValueError("Longitude must be between -180 and 180 degrees.")
        return SimpleNamespace(
            label="Entered coordinates", latitude=latitude, longitude=longitude,
            timezone=request.GET.get("timezone", "UTC"),
        )
    resolved = geocode_zip(request.user.zip_code)
    return SimpleNamespace(
        label=resolved.label,
        latitude=resolved.latitude,
        longitude=resolved.longitude,
        timezone=request.user.timezone,
    )


def _event_types(request):
    values = request.GET.getlist("type") or request.GET.get("types", "").split(",")
    values = [value.strip().upper() for value in values if value.strip()]
    try:
        return [EventType(value) for value in values]
    except ValueError:
        raise ValueError("Unknown event type.")


def _serialize(event, timezone, saved_ids):
    local_start = event.start_time_utc.astimezone(timezone)
    local_peak = event.peak_time_utc.astimezone(timezone) if event.peak_time_utc else None
    local_end = event.end_time_utc.astimezone(timezone) if event.end_time_utc else None
    return {
        "id": event.external_id,
        "eventType": event.event_type.value,
        "title": event.title,
        "startTimeUtc": event.start_time_utc.isoformat(),
        "startTimeLocal": local_start.isoformat(),
        "peakTimeUtc": event.peak_time_utc.isoformat() if event.peak_time_utc else None,
        "peakTimeLocal": local_peak.isoformat() if local_peak else None,
        "endTimeUtc": event.end_time_utc.isoformat() if event.end_time_utc else None,
        "endTimeLocal": local_end.isoformat() if local_end else None,
        "visibilityStatus": event.visibility_status.value,
        "latitude": event.latitude,
        "longitude": event.longitude,
        "source": event.source,
        "description": event.description,
        "isSaved": event.external_id in saved_ids,
    }


def events_api(request):
    if not request.user.is_authenticated and not any(
        field in request.GET for field in ("latitude", "longitude", "location_id")
    ):
        return _error(401, "AUTHENTICATION_REQUIRED", "Provide latitude and longitude, or sign in to use your profile location.")
    try:
        user_timezone = ZoneInfo(request.user.timezone if request.user.is_authenticated else request.GET.get("timezone", "UTC"))
        start = _date(request.GET.get("start"), datetime.now(user_timezone).date())
        end = _date(request.GET.get("end"), start + timedelta(days=30))
        start_time = _boundary(start)
        end_time = _boundary(end, end=True)
        if end_time < start_time:
            raise ValueError("end must not be before start")
        if (end_time.date() - start_time.date()).days > 31:
            raise ValueError("Event ranges cannot exceed 32 UTC calendar days")
        event_types = _event_types(request)
        location = _location(request)
        timezone = ZoneInfo(location.timezone)
        events, provider_errors = get_events_for_location(
            location, start_time.date(), end_time.date(), event_types, include_extended=True
        )
        events = [event for event in events if start_time <= event.start_time_utc <= end_time]
    except OverflowError:
        return _error(422, "VALIDATION_ERROR", "Date range is outside supported calendar bounds.")
    except (ValueError, ZoneInfoNotFoundError) as exc:
        return _error(422, "VALIDATION_ERROR", str(exc))
    except LookupError:
        return _error(404, "LOCATION_NOT_FOUND", "That location is not available.")
    except ProviderError as exc:
        return _error(503, exc.code, exc.message)

    saved_ids = set(
        SavedEvent.objects.filter(owner=request.user, event_id__in=[event.external_id for event in events])
        .values_list("event_id", flat=True)
    ) if request.user.is_authenticated else set()
    return JsonResponse({
        "location": {
            "label": location.label,
            "latitude": float(location.latitude),
            "longitude": float(location.longitude),
            "timezone": location.timezone,
        },
        "start": start.isoformat(),
        "end": end.isoformat(),
        "data": [_serialize(event, timezone, saved_ids) for event in events],
        "errors": [{"provider": error.provider, "code": error.code, "message": error.message} for error in provider_errors],
    })
