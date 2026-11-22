import os
import httpx
import json

from app.telemetry import tracer
from opentelemetry.trace import Status, StatusCode


class LLMServiceError(Exception):
    pass


class LocalLLMClient:

    def __init__(self):

        self.base_url = os.getenv(
            "LLM_BASE_URL",
            "http://llm-service:8080"
        )

        self.model = os.getenv(
            "LLM_MODEL",
            "qwen3"
        )

        self.max_tokens = int(
            os.getenv("LLM_MAX_TOKENS", "1024")
        )

        self.client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(
                connect=5.0,
                read=240.0,
                write=40.0,
                pool=10.0
            )
        )

    def generate(
        self,
        messages: list,
        response_schema: dict = None,
        task_type: str = "unspecified",
        temperature: float = 0.2,
        max_tokens: int = None
    ):

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": 0.9,
            "max_tokens": max_tokens or self.max_tokens,
            "stream": False
        }

        if response_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "llm_response",
                    "strict": True,
                    "schema": response_schema
                }
            }

        with tracer.start_as_current_span("llm." + task_type) as span:

            try:

                span.set_attribute("llm.model", self.model)
                span.set_attribute("llm.query.payload", json.dumps(payload))
                span.set_attribute(
                    "llm.response_format",
                    "json" if response_schema else "text"
                )

                response = self.client.post(
                    "/v1/chat/completions",
                    json=payload
                )

                response.raise_for_status()

                result = response.json()

                span.set_attribute("llm.result", json.dumps(result))

                answer = (
                    result["choices"][0]["message"]["content"]
                )

                if not isinstance(answer, str) or not answer.strip():
                    raise LLMServiceError(
                        "LLM returned an empty response"
                    )

                span.set_attribute("llm.status", "success")
                span.set_attribute("llm.answer", answer)

                return answer.strip()

            except httpx.TimeoutException as e:

                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, str(e)))

                raise LLMServiceError(
                    "LLM inference timed out"
                ) from e

            except httpx.HTTPStatusError as e:

                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, str(e)))

                raise LLMServiceError(
                    f"LLM returned HTTP {e.response.status_code}"
                ) from e

            except httpx.HTTPError as e:

                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, str(e)))

                raise LLMServiceError(
                    "Unable to communicate with LLM service"
                ) from e

    def close(self):
        self.client.close()