# Initialize OpenTelemetry first
from app.telemetry import tracer
import os
import sqlite3
import logging
import traceback
from opentelemetry.sdk._logs import LoggingHandler
from app import rag
from app import markdown_renderer

# import logging
from flask import Flask, request, jsonify, render_template
from opentelemetry.instrumentation.flask import FlaskInstrumentor

from .database_chromadb import client, get_anime_collection


app = Flask(__name__)

# Configure Flask logging
app.logger.setLevel(logging.INFO)
app.logger.propagate = True
logger = app.logger

FlaskInstrumentor().instrument_app(app)

# Import utility functions from utils.py
from app import utils


@app.route('/', methods=['GET'])
@tracer.start_as_current_span("landing_page")
def landing_page():
    """Landing page with search form."""
    return render_template('app/index.html')


@app.route('/health', methods=['GET'])
@tracer.start_as_current_span("health_check")
def health_check():
    """Health check endpoint with service status."""
    status = {
        'status': 'healthy',
        'timestamp': '2024-01-01T00:00:00.000Z',
        'services': {}
    }
    try:
        collections = client.list_collections()
        status['services']['chromadb'] = {
            'status': 'connected',
            'collections': len(collections)
        }
    except Exception as e:
        status['status'] = 'unhealthy'
        status['services']['chromadb'] = f'error: {str(e)}'

    # Note: Grafana Tempo is now used - traces are exported via OTLP to Collector
    # The health check only verifies ChromaDB connectivity
    status['services']['otel-collector'] = {
        'status': 'healthy' if utils.check_otel_collector() else 'unhealthy',
        'export_method': 'OTLP to OpenTelemetry Collector'
    }
    return jsonify(status)


@app.route('/api/search-results', methods=['POST'])
@tracer.start_as_current_span("search_results")
def search_results():
    """Search for anime and return HTML partial for display.
    This endpoint returns an HTML template that can be used with htmx to update the results placeholder.
    """
    try:
        
        query = request.form.get('query', None)
        results, request_type = rag.handle_user_query(query=query)
        logger.info(results)
        html_content = "No Results"

        if request_type == "recommendation":
            animes = {}
            for recommendation in results:
                anime = utils.get_anime_by_uuid(recommendation["anime_id"])
                animes[recommendation["anime_id"]] = anime
            html_content = render_template('app/_recommendation_results.html', result=results, anime=animes)

        if request_type == "comparison":
            animes = {}
            for anime_id in results["anime_ids"]:
                anime = utils.get_anime_by_uuid(anime_id)
                animes[anime_id] = anime
            html_content = render_template('app/_comparison_results.html', result=results, anime=animes)

        if request_type == "general":
            html_content = markdown_renderer.render_markdown(results)
        
        return html_content
        
    except Exception as e:
        # Return an error HTML message using the error template

        # this is unsafe and should be removed later
        full_error = traceback.format_exc()
        html_content = render_template('app/error.html', error=full_error)
        
        return html_content


@app.route('/api/load_collection', methods=['GET'])
@tracer.start_as_current_span("load_collection")
def load_collection():
    """Load anime collection from source data via SQLite.

    Data flow: CSV → SQLite (with UUID IDs) → ChromaDB (same UUID IDs).

    Optional query params:
        limit: only load the top-N ranked records (handy for development)
    """
    limit = request.args.get('limit', type=int)
    logger.info(f"LOADING ANIME COLLECTION (CSV → SQLite → ChromaDB, limit={limit})")
    try:
        utils.load_anime_collection(limit=limit)
    except Exception as e:
        logger.exception("FAILED LOADING ANIME COLLECTION")
        return jsonify({'status': 'error', 'error': str(e)}), 500

    conn = sqlite3.connect(os.getenv("ANIME_DB_PATH", os.path.join("data", "anime_data.db")))
    count = conn.execute("SELECT COUNT(*) FROM anime").fetchone()[0]
    conn.close()
    logger.info("FINISHED LOADING ANIME COLLECTION")
    return jsonify({'status': 'ok', 'sqlite_records': count})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
