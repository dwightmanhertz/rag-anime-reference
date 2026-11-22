FROM ghcr.io/ggml-org/llama.cpp:server

WORKDIR /app

RUN mkdir -p /models

ADD https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_K_M.gguf /models/model.gguf

EXPOSE 8080

ENTRYPOINT ["/app/llama-server"]