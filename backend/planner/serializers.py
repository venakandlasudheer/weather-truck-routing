from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from .services.geometry import haversine_miles
from .services.mapbox import Place

MAX_LOAD_LB = 150_000  # well above the 80,000 lb legal limit, to allow permitted loads
MAX_DAYS_AHEAD = 14  # leaves room inside Open-Meteo's 16-day forecast for the trip itself


class PlaceSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lon = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(required=False, allow_blank=True, max_length=300, default="")


def to_place(validated: dict) -> Place:
    return Place(lat=validated["lat"], lon=validated["lon"], label=validated["label"])


def _check_departure(value):
    now = timezone.now()
    if value < now - timedelta(hours=2):
        raise serializers.ValidationError("Departure can't be in the past.")
    if value > now + timedelta(days=MAX_DAYS_AHEAD):
        raise serializers.ValidationError(f"Forecasts only reach about {MAX_DAYS_AHEAD} days ahead.")
    return value


class AnalyzeSerializer(serializers.Serializer):
    origin = PlaceSerializer()
    destination = PlaceSerializer()
    departure = serializers.DateTimeField()
    load_weight_lb = serializers.FloatField(min_value=1, max_value=MAX_LOAD_LB)
    interval_miles = serializers.ChoiceField(choices=[10, 25, 50], default=25)
    weather_mode = serializers.ChoiceField(choices=["live", "demo"], default="live")

    def validate_departure(self, value):
        return _check_departure(value)

    def validate_interval_miles(self, value):
        return int(value)

    def validate(self, attrs):
        o, d = attrs["origin"], attrs["destination"]
        if haversine_miles((o["lon"], o["lat"]), (d["lon"], d["lat"])) < 1:
            raise serializers.ValidationError({"destination": "Origin and destination are the same place."})
        return attrs


class HeatmapSerializer(serializers.Serializer):
    points = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=1,
        max_length=400,
    )
    departure = serializers.DateTimeField()
    load_weight_lb = serializers.FloatField(min_value=1, max_value=MAX_LOAD_LB)
    weather_mode = serializers.ChoiceField(choices=["live", "demo"], default="live")

    def validate_departure(self, value):
        return _check_departure(value)

    def validate_points(self, value):
        for lat, lon in value:
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise serializers.ValidationError("Each point must be [lat, lon] within valid ranges.")
        return value
