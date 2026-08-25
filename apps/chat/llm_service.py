"""
LLMService — Interface to Groq API for ultra-fast answer generation.

==========================================================================
WHY GROQ?
==========================================================================
Groq is an LLM inference provider that runs open-source models on custom
LPU (Language Processing Unit) hardware. Key advantages:

  1. SPEED: ~10x faster than OpenAI/Gemini. Llama 3.3 70B generates
     ~300 tokens/second on Groq vs ~30 tokens/second on other providers.
     Your answers come back in under 1 second.

  2. FREE TIER: Very generous — 30 requests/minute, 14,400 requests/day,
     6,000 tokens/minute. More than enough for development and demos.

  3. OPEN MODELS: Runs Llama 3.3 70B (Meta's best open model),
     Mixtral, Gemma, etc. No vendor lock-in.

  4. OpenAI-COMPATIBLE API: Uses the exact same chat completions format
     as OpenAI (system/user messages, temperature, max_tokens), so
     switching between providers requires minimal code changes.

==========================================================================
ABOUT THE MODEL: llama-3.3-70b-versatile
==========================================================================
  Llama 3.3 70B is Meta's latest open-source LLM:
  - 70 billion parameters (large enough for complex reasoning)
  - Trained on 15 trillion tokens of text
  - Competitive with GPT-4o-mini on most benchmarks
  - Excellent at following instructions and citing sources
  - "versatile" = general-purpose variant (vs code-specific or chat-specific)

  For RAG specifically, Llama 3.3 70B is great because:
  - Follows the "answer only from context" instruction reliably
  - Produces well-structured, citation-rich answers
  - Handles technical/engineering content well

==========================================================================
WHAT IS TEMPERATURE? (0 = DETERMINISTIC, 1 = CREATIVE)
==========================================================================
Temperature controls the RANDOMNESS of the model's output.

  Temperature = 0 (deterministic):
    Always picks the highest-probability next word.
    Same input → same output every time.

  Temperature = 0.1 (our setting):
    Nearly deterministic with tiny variation.
    Best for: factual answers from source documents.

  Temperature = 1.0 (creative):
    High randomness, diverse but potentially inaccurate outputs.

==========================================================================
GROQ FREE TIER LIMITS
==========================================================================
  - 30 requests/minute (RPM)
  - 14,400 requests/day (RPD)
  - 6,000 tokens/minute
  - No credit card required
  - Cost: $0.00

  For comparison, our system uses ~3,000 tokens per query:
  - 14,400 requests/day = more than enough
  - Even at 100 queries/day, that's < 1% of the daily limit
"""

import logging
import time

from django.conf import settings
from groq import Groq

from apps.core.rate_limits import increment_llm_token_usage

logger = logging.getLogger(__name__)


class LLMService:
    """
    Handles all communication with the Groq API.

    Groq uses the OpenAI-compatible chat completions format, so the
    message structure from PromptBuilder works directly — no conversion
    needed (unlike Gemini which required system_instruction).

    Usage:
        llm = LLMService()
        result = llm.generate_answer(messages)
        # result['answer_text'] → the generated answer
    """

    def __init__(self):
        """
        Initialize the Groq client.

        Reads the API key from Django settings (which reads from .env).
        """
        api_key = getattr(settings, 'GROQ_API_KEY', '')
        if not api_key:
            logger.error(
                "GROQ_API_KEY not set in .env — LLM calls will fail. "
                "Get your free key from https://console.groq.com/keys"
            )

        self.client = Groq(api_key=api_key)
        self.model = getattr(settings, 'GROQ_MODEL', 'llama-3.3-70b-versatile')
        self.max_tokens = getattr(settings, 'GROQ_MAX_TOKENS', 1024)
        self.temperature = getattr(settings, 'GROQ_TEMPERATURE', 0.1)

        logger.info(
            f"LLMService initialized: model={self.model}, "
            f"temp={self.temperature}, max_tokens={self.max_tokens}"
        )

    def generate_answer(self, messages: list[dict]) -> dict:
        """
        Call Groq and return the generated answer.

        Args:
            messages: List of message dicts from PromptBuilder:
                      [{"role": "system", ...}, {"role": "user", ...}]

        Groq uses the SAME format as OpenAI — system/user messages work
        directly. No conversion needed (unlike Gemini).

        Returns:
            {
                "answer_text": "Based on [1], you should run kubectl...",
                "total_tokens_used": 3200,
                "prompt_tokens": 2900,
                "completion_tokens": 300,
                "model": "llama-3.3-70b-versatile",
                "response_time_ms": 450,
                "error": None
            }
        """
        start_time = time.time()

        try:
            # =================================================================
            # THE API CALL
            # =================================================================
            # Groq uses the OpenAI-compatible chat.completions.create() format.
            # The messages list goes in directly — no conversion needed.
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )

            # =================================================================
            # EXTRACT THE ANSWER
            # =================================================================
            # Same structure as OpenAI: response.choices[0].message.content
            answer_text = response.choices[0].message.content.strip()

            # =================================================================
            # EXTRACT TOKEN USAGE
            # =================================================================
            usage = response.usage
            prompt_tokens = usage.prompt_tokens
            completion_tokens = usage.completion_tokens
            total_tokens = usage.total_tokens

            response_time_ms = int((time.time() - start_time) * 1000)

            logger.info(
                f"Groq response: {total_tokens} tokens "
                f"(prompt={prompt_tokens}, completion={completion_tokens}), "
                f"time={response_time_ms}ms"
            )
            increment_llm_token_usage(total_tokens)

            return {
                'answer_text': answer_text,
                'total_tokens_used': total_tokens,
                'prompt_tokens': prompt_tokens,
                'completion_tokens': completion_tokens,
                'model': self.model,
                'response_time_ms': response_time_ms,
                'error': None,
            }

        except Exception as e:
            error_type = type(e).__name__
            error_str = str(e)

            if 'authentication' in error_str.lower() or 'api_key' in error_str.lower():
                error_msg = (
                    "Invalid Groq API key. Check GROQ_API_KEY in your .env file. "
                    "Get a free key from https://console.groq.com/keys"
                )
            elif 'rate_limit' in error_str.lower() or 'too many' in error_str.lower():
                error_msg = (
                    "Groq rate limit exceeded. Free tier allows 30 requests/minute "
                    "and 14,400 requests/day. Wait 60 seconds and try again."
                )
            elif 'timeout' in error_str.lower():
                error_msg = (
                    "Groq API timed out. Try again in a few seconds."
                )
            else:
                error_msg = f"Groq API error: {error_type}: {error_str}"

            logger.error(f"LLM error: {error_msg}")
            return self._error_response(error_msg, start_time)

    @staticmethod
    def _error_response(error_msg: str, start_time: float) -> dict:
        """Build a standardized error response."""
        return {
            'answer_text': '',
            'total_tokens_used': 0,
            'prompt_tokens': 0,
            'completion_tokens': 0,
            'model': '',
            'response_time_ms': int((time.time() - start_time) * 1000),
            'error': error_msg,
        }
