from enum import Enum


class LLMTask(Enum):

    ANIME_EXTRACTION = "anime_extraction"

    ANIME_COMPARISON = "comparison"

    CONTEXT_SUMMARY = "context_summary"
    
    GENERAL_QUESTION = "general"

    QUERY_CLASSIFICATION = "query_classification"

    RECOMMENDATION_RETRIEVAL = "recommendation_retrieval"

    RECOMMENDATIONS = "recommendations"

    SHARED_THEMES = "shared_themes"
