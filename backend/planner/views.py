from django.http import JsonResponse
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import AnalyzeSerializer, HeatmapSerializer, to_place
from .services import analysis, heatmap, mapbox, weather


def health(_request):
    return JsonResponse({"status": "ok"})


def weather_health(_request):
    """Makes one real Open-Meteo request and reports the outcome (deployment diagnostics)."""
    return JsonResponse(weather.probe())


class GeocodeView(APIView):
    """GET /api/geocode/?q=dallas  ->  {"results": [{"label", "lat", "lon"}]}"""

    def get(self, request):
        query = request.query_params.get("q", "").strip()
        if len(query) < 2:
            raise serializers.ValidationError({"q": "Type at least 2 characters."})
        places = mapbox.geocode(query)
        return Response({"results": [{"label": p.label, "lat": p.lat, "lon": p.lon} for p in places]})


class AnalyzeView(APIView):
    """POST /api/analyze/ - 3 routes, ETA-aware weather risk at every checkpoint, and a recommendation."""

    def post(self, request):
        serializer = AnalyzeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        result = analysis.analyze(
            origin=to_place(data["origin"]),
            destination=to_place(data["destination"]),
            departure=data["departure"],
            load_weight_lb=data["load_weight_lb"],
            interval_miles=data["interval_miles"],
            weather_mode=data["weather_mode"],
        )
        return Response(result)


class HeatmapView(APIView):
    """POST /api/heatmap/ - risk per corridor point for each of the 49 hours after departure."""

    def post(self, request):
        serializer = HeatmapSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(heatmap.build_heatmap(data["points"], data["departure"], data["load_weight_lb"], data["weather_mode"]))
