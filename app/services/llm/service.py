import json

from app.services.llm.tasks import LLMTask
from app.services.llm.client import LocalLLMClient
from app.services.llm.prompt_builder import build_messages


class LLMApplicationService:

    def __init__(self):
        self.client = LocalLLMClient()

    def execute(
        self,
        task: LLMTask,
        query: str,
        context: str
    ):

        messages, response_schema = build_messages(
            task=task,
            query=query,
            context=context
        )

        response = self.client.generate(
            messages=messages,
            response_schema=response_schema
        )

        if response_schema is not None:
            try:
                return json.loads(response)
            except json.JSONDecodeError as e:
                raise ValueError(
                    "LLM returned invalid JSON"
                ) from e

        return response

    def close(self):
        self.client.close()