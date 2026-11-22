import html

from app.services.llm.tasks import LLMTask

from app.services.llm.prompts import (
    anime_extraction,
    comparison,
    context_summary,
    general,
    query_classification,
    recommendations_retrieval,
    recommendations,
    shared_themes
)


PROMPTS = {
    LLMTask.ANIME_EXTRACTION: anime_extraction,
    LLMTask.ANIME_COMPARISON: comparison,
    LLMTask.CONTEXT_SUMMARY: context_summary,
    LLMTask.GENERAL_QUESTION: general,
    LLMTask.QUERY_CLASSIFICATION: query_classification,
    LLMTask.RECOMMENDATION_RETRIEVAL: recommendations_retrieval,
    LLMTask.RECOMMENDATIONS: recommendations,
    LLMTask.SHARED_THEMES: shared_themes
}


def build_messages(
    task: LLMTask,
    query: str,
    context: str
):

    prompt = PROMPTS.get(task)

    if prompt is None:
        raise ValueError(f"Unsupported LLM task: {task}")

    safe_query = html.escape(query, quote=True)
    safe_context = html.escape(context, quote=True)

    user_prompt = f"""
<reference_context>
{safe_context}
</reference_context>

<user_question>
{safe_query}
</user_question>
"""

    messages = [
        {
            "role": "system",
            "content": prompt.SYSTEM_PROMPT
        },
        {
            "role": "user",
            "content": user_prompt
        }
    ]

    return messages, prompt.RESPONSE_SCHEMA, task.value