"""drf-spectacular postprocessing hooks for Parsense v1.0."""


def add_metrics_scrape_path(result, generator, request, public):
    """Inject GET /api/v1/metrics/ (plain Django view returning Prometheus text)."""
    paths = result.setdefault("paths", {})
    if "/api/v1/metrics/" in paths:
        return result
    paths["/api/v1/metrics/"] = {
        "get": {
            "operationId": "api_v1_metrics_retrieve",
            "tags": ["Ops & Monitoring"],
            "summary": "Prometheus scrape endpoint",
            "description": (
                "Prometheus exposition format (text/plain). Scraped internally by "
                "Prometheus on daphne:8000; nginx returns 404 publicly."
            ),
            "security": [],
            "responses": {
                "200": {
                    "description": "Prometheus exposition format",
                    "content": {"text/plain": {"schema": {"type": "string"}}},
                }
            },
        }
    }
    return result
