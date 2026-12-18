from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# Per-model options read by llm_core:
#   send_temperature  (openai) send `temperature`; some reasoning models reject it
#   reasoning_effort  (openai) e.g. "none" / "minimal"; None = provider default
#   thinking_budget   (google, Gemini 2.5) 0 disables thinking
#   thinking_level    (google, Gemini 3.x) "minimal" = lowest; None = provider default
# Reasoning/thinking is disabled for every model.

LLM_CONFIGS = {
    "luna": {
        "provider": "openai",
        "model": "gpt-6-luna",
        "api_key_env": "OPENAI_API_KEY",
        "send_temperature": True,
        "reasoning_effort": "none",
    },
    "flash-lite": {
        "provider": "google",
        "model": "gemini-3.5-flash-lite",
        "api_key_env": "GOOGLE_API_KEY",
        "thinking_level": "minimal",  # thinking_budget=0 is rejected
    },
    # dated snapshot pinned for reproducibility
    "deepseek": {
        "provider": "together",
        "model": "deepseek-ai/DeepSeek-V4.1-Flash-1214",
        "api_key_env": "TOGETHER_API_KEY",
        "extra_body": {"reasoning": {"enabled": False}},
    },

    # Models of the earlier experiments
    "gpt4o-mini": {
        "provider": "openai",
        "model": "gpt-4o-mini",
        "api_key_env": "OPENAI_API_KEY",
    },
    "gpt54-mini": {
        "provider": "openai",
        "model": "gpt-5.4-mini",
        "api_key_env": "OPENAI_API_KEY",
    },
    "gemini": {
        "provider": "google",
        "model": "gemini-2.5-flash-lite",
        "api_key_env": "GOOGLE_API_KEY",
    },
    "llama": {
        "provider": "together",
        "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
        "api_key_env": "TOGETHER_API_KEY",
    },
}

# order = table order
EXPERIMENT_MODELS = ["luna", "flash-lite", "deepseek"]
PROFILE_GEN_MODEL = "luna"
