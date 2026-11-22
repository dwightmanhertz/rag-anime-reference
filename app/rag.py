from app.services.llm.prompt_builder import build_messages
from app.services.llm.tasks import LLMTask
from app.services.llm.client import LocalLLMClient
from app import database_sqlite as sqlite_db
from app import database_chromadb as chroma_db
from app import utils
from app import title_extractor
from app.telemetry import tracer
import json

@tracer.start_as_current_span("handle_user_query")
def handle_user_query(query):
    llm_client = LocalLLMClient()
    messages, response_schema, task_type = build_messages(task=LLMTask.QUERY_CLASSIFICATION, query=query, context="")
    choice = json.loads(llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type))["choice"]

    if choice == 'comparison':
        result = handle_comparison(query=query)
        return result, 'comparison'

    if choice == 'recommendation':
        result = handle_recommendation(query=query)
        return result, 'recommendation'
    
    result = handle_general(query=query)
    return result, 'general'
    

def handle_comparison(query):
    with tracer.start_as_current_span("handle_comparison") as span:
        span.set_attribute("query", query)
        llm_client = LocalLLMClient()
        messages, response_schema, task_type = build_messages(task=LLMTask.ANIME_EXTRACTION, query=query, context="")
        anime_titles = json.loads(llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type))["anime"]
        
        span.set_attribute("extracted_anime.titles", json.dumps(anime_titles))

        context_strings = []
        for title in anime_titles:
            records = sqlite_db.search_anime_sqlite(query=title, n_results=8)
            context_strings.append(sqlite_db_results_to_context_string(records=records))

        context_string = "\n".join(context_strings)

        span.set_attribute("extracted_anime.contexts", context_string)

        # summarize animes found above
        summaries = context_summary_request(query=query, context=context_string)
        summaries_context_string = get_anime_summaries_context_string(summaries)

        span.set_attribute("extracted_anime.summarized_contexts", summaries_context_string)

        messages, response_schema, task_type = build_messages(task=LLMTask.ANIME_COMPARISON, query=query, context=summaries_context_string)
        result = json.loads(llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type))

        span.set_attribute("result", json.dumps(result))

    return result


def handle_recommendation(query):
    with tracer.start_as_current_span("handle_recommendation") as span:
        span.set_attribute("query", query)
        mentioned_animes_context_string = context_extracted_animes(query)
        span.set_attribute("mentioned_anime_contexts", mentioned_animes_context_string)
        if len(mentioned_animes_context_string) > 0:
            anime_summaries_context_string = context_anime_summary(query=query, context=mentioned_animes_context_string)
            span.set_attribute("mentioned_anime_summarized_contexts", anime_summaries_context_string)
            symantic_anime_context_string = context_symantic_anime(query=query, context=anime_summaries_context_string)
            span.set_attribute("semantic_queries_contexts", symantic_anime_context_string)
        else:
            symantic_anime_context_string = context_symantic_anime(query=query, context="")
            span.set_attribute("semantic_queries_contexts", symantic_anime_context_string)

        result = recommendation_request(query=query, context=symantic_anime_context_string)
        span.set_attribute("result", json.dumps(result))

    return result


def handle_general(query):
    with tracer.start_as_current_span("handle_general") as span:
        span.set_attribute("query", query)
        llm_client = LocalLLMClient()
        vector_results = utils.search_anime_in_vector_db(query=query, n_results=15)
        span.set_attribute("semantic.results", json.dumps(vector_results))
        context_string = chroma_db_results_to_context_string(results=vector_results)
        span.set_attribute("semantic.context_results", context_string)
        messages, response_schema, task_type = build_messages(task=LLMTask.GENERAL_QUESTION, query=query, context=context_string)
        result = llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type)
        span.set_attribute("result", result)

    return result


@tracer.start_as_current_span("classification_request")
def classification_request(query):
    llm_client = LocalLLMClient()
    messages, response_schema, task_type = build_messages(task=LLMTask.QUERY_CLASSIFICATION, query=query, context="")
    response = llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type)
    return response["choice"]


@tracer.start_as_current_span("context_summary_request")
def context_summary_request(query, context):
    llm_client = LocalLLMClient()
    messages, response_schema, task_type = build_messages(task=LLMTask.CONTEXT_SUMMARY, query=query, context=context)
    response = json.loads(llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type))
    return response["summaries"]


@tracer.start_as_current_span("recommendation_request")
def recommendation_request(query, context):
    llm_client = LocalLLMClient()
    messages, response_schema, task_type = build_messages(task=LLMTask.RECOMMENDATIONS, query=query, context=context)
    response = json.loads(llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type))
    return response["recommendations"]


@tracer.start_as_current_span("recommendation_queries_request")
def recommendation_queries_request(query, context):
    llm_client = LocalLLMClient()
    messages, response_schema, task_type = build_messages(task=LLMTask.RECOMMENDATION_RETRIEVAL, query=query, context=context)
    response = json.loads(llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type))
    return response["queries"]


@tracer.start_as_current_span("anime_extraction_request")
def anime_extraction_request(query):
    llm_client = LocalLLMClient()
    messages, response_schema, task_type = build_messages(task=LLMTask.ANIME_EXTRACTION, query=query, context=query)
    response = json.loads(llm_client.generate(messages=messages, response_schema=response_schema, task_type=task_type))
    return response["anime"]


@tracer.start_as_current_span("anime_extraction")
def anime_extraction(query):
    return [t["title"] for t in title_extractor.extract_titles(query)]


@tracer.start_as_current_span("context_anime_summary")
def context_anime_summary(query, context):
    summaries = context_summary_request(query=query, context=context)
    summaries_context_string = get_anime_summaries_context_string(summaries)
    return summaries_context_string


@tracer.start_as_current_span("context_symantic_anime")
def context_symantic_anime(query, context):
    vectorydb_queries = recommendation_queries_request(query=query, context=context)
    context_strings = []
    
    for vectorydb_query in vectorydb_queries:
        results = utils.search_anime_in_vector_db(query=vectorydb_query, n_results=6)
        context_strings.append(chroma_db_results_to_context_string(results=results))
    
    context_string = "\n".join(context_strings)
    return context_string


@tracer.start_as_current_span("context_extracted_animes")
def context_extracted_animes(query):
    # anime_titles = anime_extraction_request(query)
    anime_titles = anime_extraction(query)
    if len(anime_titles) == 0:
        return ""
    else:
        context_strings = []
        for title in anime_titles:
            records = sqlite_db.search_anime_sqlite(query=title, n_results=6)
            context_strings.append(sqlite_db_results_to_context_string(records=records))

        context_string = "\n".join(context_strings)
        return context_string


@tracer.start_as_current_span("chroma_db_anime_results_to_context_data")
def chroma_db_anime_results_to_context_data(results):
    contexts = []
    for i in range(len(results["ids"][0])):
        context = {
            "id": results["ids"][0][i],
            "title": results["metadatas"][0][i].get("title", None),
            "document": results["documents"][0][i],
            "duration": results["metadatas"][0][i].get("duration", None),
            "episodes": results["metadatas"][0][i].get("episodes", None),
            "favorites": results["metadatas"][0][i].get("favorites", None),
            "genres": results["metadatas"][0][i].get("genres", None),
            "rating": results["metadatas"][0][i].get("rating", None),
            "score": results["metadatas"][0][i].get("score", None),
            "studio": results["metadatas"][0][i].get("studio", None),
            "year": results["metadatas"][0][i].get("year", None)
        }
        contexts.append(context)

    return contexts


@tracer.start_as_current_span("sqlite_db_anime_results_to_context_data")
def sqlite_db_anime_results_to_context_data(records):
    contexts = []
    for record in records:
        context = {
            "id": record.get("id", None),
            "title": record.get("title", None),
            "document": utils.get_anime_document(record),
            "duration": record.get("duration", None),
            "episodes": record.get("episodes", None),
            "favorites": record.get("favorites", None),
            "genres": record.get("genres", None),
            "rating": record.get("rating", None),
            "score": record.get("score", None),
            "studio": record.get("studio", None),
            "year": record.get("year", None)
        }
        contexts.append(context)

    return contexts


@tracer.start_as_current_span("get_anime_prompt_context_string")
def get_anime_prompt_context_string(anime_context_datas):
    anime_contexts = []
    for anime in anime_context_datas:
        id = anime["id"]
        document_text = anime["document"]

        anime_context = (
            f"<anime id=\"{id}\">\n"
            f"{document_text}\n"
            f"</anime>\n"
        )

        anime_contexts.append(anime_context)
    return "\n".join(anime_contexts)


@tracer.start_as_current_span("get_anime_summaries_context_string")
def get_anime_summaries_context_string(summaries):
    contexts = []
    for summary in summaries:

        title = summary["anime_name"]
        anime_ids = ",".join(summary["anime_ids"])
        summary = summary["summary"]

        contexts.append((
            f"<anime_summary anime_ids=\"{anime_ids}\">\n"
            f"TITLE: {title}\n"
            f"SUMMARY: {summary}\n"
            f"</anime_summary>\n"
        ))

    return "\n".join(contexts)


def chroma_db_results_to_context_string(results):
    return get_anime_prompt_context_string(chroma_db_anime_results_to_context_data(results))


def sqlite_db_results_to_context_string(records):
    return get_anime_prompt_context_string(sqlite_db_anime_results_to_context_data(records))


