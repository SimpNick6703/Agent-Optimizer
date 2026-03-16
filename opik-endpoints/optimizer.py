import os
import time
import logging
import argparse
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(override=True)

parser = argparse.ArgumentParser()
parser.add_argument("--dataset", type=str, required=True, help="Dataset name to optimize")
parser.add_argument("--job-id", type=str, required=True, help="Job ID for logging")
args = parser.parse_args()

DATASET_NAME = args.dataset
JOB_ID = args.job_id

Path("logs").mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(f'logs/job_{JOB_ID}.log', mode='a', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

import opik
import litellm
from opik_optimizer import ChatPrompt, MetaPromptOptimizer
from opik.evaluation.metrics import LevenshteinRatio
from opik.evaluation.metrics.score_result import ScoreResult

PORTKEY_API_KEY = os.getenv("OPENAI_API_KEY")
PORTKEY_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.portkey.ai/v1")
MODEL_NAME = os.getenv("OPENAI_MODEL_NAME", "gpt-4o-mini")

logger.info("=" * 60)
logger.info(f"Starting optimization: {datetime.now().isoformat()}")
logger.info(f"Model: {MODEL_NAME}")
logger.info("=" * 60)

try:
    test_response = litellm.completion(
        model=f"openai/{MODEL_NAME}",
        messages=[{"role": "user", "content": "Say 'OK' if you can respond."}],
        api_key=PORTKEY_API_KEY,
        api_base=PORTKEY_BASE_URL
    )
    if test_response.choices[0].message.content is None:
        logger.error(f"API test: Received None content. Full response: {test_response}")
    else:
        logger.info(f"API test: {test_response.choices[0].message.content}")
except Exception as e:
    logger.error(f"API test failed: {e}")
    raise SystemExit(1)

INITIAL_SYSTEM_PROMPT = "You are a helpful assistant. Use the provided context to answer the user's query accurately."

prompt = ChatPrompt(
    messages=[
        {"role": "system", "content": INITIAL_SYSTEM_PROMPT},
        {"role": "user", "content": "Tool:\n{function_call}\n\nUser Query: {input}"}
    ],
    model=f"openai/{MODEL_NAME}",
    model_parameters={
        "api_key": PORTKEY_API_KEY,
        "api_base": PORTKEY_BASE_URL,
    }
)

logger.info(f"Loading dataset '{DATASET_NAME}'...")
client = opik.Opik()
dataset = client.get_dataset(name=DATASET_NAME)

trial_counter = {"count": 0}


def scoring_function(dataset_item: dict, llm_output: str) -> ScoreResult:
    trial_counter["count"] += 1
    expected_output = dataset_item.get("expected_output", "")

    if not llm_output or llm_output.strip() == "":
        return ScoreResult(name="levenshtein_ratio", value=0.0, reason="Empty output")

    metric = LevenshteinRatio()
    result = metric.score(reference=expected_output, output=llm_output)
    logger.info(f"Trial {trial_counter['count']}: score={result.value:.4f}")
    return result


optimizer = MetaPromptOptimizer(
    model=f"openai/{MODEL_NAME}",
    model_parameters={
        "api_key": PORTKEY_API_KEY,
        "api_base": PORTKEY_BASE_URL,
    },
    prompts_per_round=3,
    n_threads=2,
    enable_context=True,
    verbose=2,
    seed=42,
)

logger.info("Starting optimization...")
optimization_start = time.time()

try:
    result = optimizer.optimize_prompt(
        prompt=prompt,
        dataset=dataset,
        metric=scoring_function,
        n_samples=15,
        max_rounds=2,
        project_name="SystemPromptOptimization"
    )

    duration = time.time() - optimization_start
    logger.info("=" * 60)
    logger.info(f"Completed in {duration:.2f}s ({duration/60:.2f} min)")
    logger.info(f"Total trials: {trial_counter['count']}")
    logger.info("=" * 60)

    result.display()

    if hasattr(result, 'prompt') and result.prompt and hasattr(result.prompt, 'messages'):
        for msg in result.prompt.messages:
            if msg.get("role") == "system":
                optimized_prompt = msg.get("content", "")
                logger.info("OPTIMIZED SYSTEM PROMPT:")
                logger.info(optimized_prompt)
                prompt_file = Path("logs") / f"prompt_{JOB_ID}.txt"
                prompt_file.write_text(optimized_prompt, encoding="utf-8")
                logger.info(f"Saved to: {prompt_file}")
                break

except Exception as e:
    logger.error(f"Optimization failed: {e}")
    import traceback
    logger.error(traceback.format_exc())
    raise

logger.info(f"Completed at {datetime.now().isoformat()}")
