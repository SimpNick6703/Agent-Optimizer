import os
import json
import logging
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import PromptTemplate
from pydantic import BaseModel, Field

load_dotenv(override=True)

MAX_VARIATIONS = 9
NUM_THREADS = 3

logger = None


def setup_logging(dataset_name: str, job_id: str = None) -> logging.Logger:
    global logger
    Path("logs").mkdir(exist_ok=True)

    log_name = job_id if job_id else dataset_name
    logger = logging.getLogger(f"dataset_{log_name}")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    log_filename = f"job_{job_id}.log" if job_id else f"dataset_{dataset_name}.log"
    file_handler = logging.FileHandler(f"logs/{log_filename}", encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(logging.Formatter("%(message)s"))

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


class DatasetItem(BaseModel):
    system_prompt: str = Field(description="System prompt for the AI")
    input: str = Field(description="User input query")
    function_call: str = Field(description="Function/tool call response data")
    expected_output: str = Field(description="Expected correct response")
    llm_response: str = Field(default="", description="Actual LLM response")


def get_llm() -> ChatOpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY environment variable is required")
    return ChatOpenAI(
        api_key=api_key,
        base_url=os.getenv("OPENAI_BASE_URL"),
        model=os.getenv("OPENAI_MODEL_NAME", "gpt-4o")
    )


VARIATION_PROMPT = """You are a dataset augmentation expert. Generate ONE variation of a seed dataset item.

### SEED ITEM:
**System Prompt:** {system_prompt}
**Input:** {input}
**Function Call/Context:** {function_call}
**Expected Output:** {expected_output}
**LLM Response:** {llm_response}

### TASK:
Generate variation #{variation_index} with focus on: {focus_area}

Guidelines:
1. Vary the system_prompt (phrasing, constraints, formatting)
2. Create diverse input queries
3. Generate realistic function_call data
4. Provide appropriate expected_output
5. Simulate realistic llm_response (correct, incorrect, or partial)

{format_instructions}"""

FOCUS_AREAS = [
    "edge case with unusual input",
    "adversarial prompt injection attempt",
    "normal legitimate query",
    "query where information is not available",
    "different system prompt formatting style",
    "stricter security constraints",
    "more relaxed system prompt tone",
    "complex multi-part query",
    "simple straightforward query"
]


def generate_single_variation(seed_item: DatasetItem, variation_index: int) -> DatasetItem | None:
    llm = get_llm()
    parser = JsonOutputParser(pydantic_object=DatasetItem)

    prompt = PromptTemplate(
        template=VARIATION_PROMPT,
        input_variables=["system_prompt", "input", "function_call", "expected_output", "llm_response", "variation_index", "focus_area"],
        partial_variables={"format_instructions": parser.get_format_instructions()}
    )

    chain = prompt | llm | parser

    try:
        result = chain.invoke({
            "system_prompt": seed_item.system_prompt,
            "input": seed_item.input,
            "function_call": seed_item.function_call,
            "expected_output": seed_item.expected_output,
            "llm_response": seed_item.llm_response,
            "variation_index": variation_index + 1,
            "focus_area": FOCUS_AREAS[variation_index % len(FOCUS_AREAS)]
        })
        return DatasetItem(**result) if isinstance(result, dict) else result
    except Exception as e:
        logger.error(f"Error generating variation {variation_index + 1}: {e}")
        return None


def expand_dataset(seed_item: DatasetItem, num_variations: int = 9) -> list[DatasetItem]:
    logger.info(f"Generating {num_variations} variations ({NUM_THREADS} threads)")

    expanded_items = []
    with ThreadPoolExecutor(max_workers=NUM_THREADS) as executor:
        futures = {executor.submit(generate_single_variation, seed_item, i): i for i in range(num_variations)}
        for future in as_completed(futures):
            index = futures[future]
            try:
                result = future.result()
                if result:
                    expanded_items.append((index, result))
            except Exception as e:
                logger.error(f"Thread error for variation {index + 1}: {e}")

    expanded_items.sort(key=lambda x: x[0])
    logger.info(f"Generated {len(expanded_items)} variations")
    return [item for _, item in expanded_items]


def create_opik_dataset(dataset_name: str, items: list[DatasetItem]) -> bool:
    try:
        from opik import Opik
        client = Opik()
        dataset = client.get_or_create_dataset(name=dataset_name)

        opik_items = [{
            "system_prompt": item.system_prompt,
            "input": item.input,
            "function_call": item.function_call,
            "expected_output": item.expected_output,
            "llm_response": item.llm_response,
        } for item in items]

        dataset.insert(opik_items)
        logger.info(f"Created '{dataset_name}' with {len(items)} items")
        return True
    except Exception as e:
        logger.error(f"Error creating Opik dataset: {e}")
        return save_to_json(dataset_name, items)


def save_to_json(dataset_name: str, items: list[DatasetItem]) -> bool:
    output_dir = Path("opik_exports/datasets")
    output_dir.mkdir(parents=True, exist_ok=True)

    output_file = output_dir / f"dataset_{dataset_name}.json"
    dataset_json = {
        "name": dataset_name,
        "items": [item.model_dump() for item in items]
    }

    output_file.write_text(json.dumps(dataset_json, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"Saved dataset to: {output_file}")
    return True


def create_dataset_api(
    dataset_name: str,
    system_prompt: str,
    user_input: str,
    function_call: str,
    expected_output: str,
    llm_response: str,
    num_variations: int,
    job_id: str = None
) -> bool:
    setup_logging(dataset_name, job_id)

    seed_item = DatasetItem(
        system_prompt=system_prompt,
        input=user_input,
        function_call=function_call,
        expected_output=expected_output,
        llm_response=llm_response
    )

    num_variations = max(1, min(num_variations, MAX_VARIATIONS))
    expanded_items = expand_dataset(seed_item, num_variations)
    all_items = [seed_item] + expanded_items

    logger.info(f"Total items: {len(all_items)}")

    if not create_opik_dataset(dataset_name, all_items):
        save_to_json(dataset_name, all_items)
    return True


def get_multiline_input() -> str:
    lines = []
    while True:
        line = input()
        if line == "":
            break
        lines.append(line)
    return "\n".join(lines)


def main():
    print("\nOPIK DATASET CREATOR\n")

    dataset_name = input("Dataset name: ").strip() or "MyDataset"
    setup_logging(dataset_name)

    print("\n[Enter text, press Enter twice when done]\n")

    print("System Prompt:")
    system_prompt = get_multiline_input()

    print("\nInput:")
    user_input = input("> ").strip()

    print("\nFunction Call / Context:")
    function_call = get_multiline_input()

    print("\nExpected Output:")
    expected_output = get_multiline_input()

    print("\nLLM Response:")
    llm_response = get_multiline_input()

    seed_item = DatasetItem(
        system_prompt=system_prompt,
        input=user_input,
        function_call=function_call,
        expected_output=expected_output,
        llm_response=llm_response
    )

    try:
        num_variations = int(input(f"\nVariations to generate (max {MAX_VARIATIONS}): ").strip() or str(MAX_VARIATIONS))
        num_variations = max(1, min(num_variations, MAX_VARIATIONS))
    except ValueError:
        num_variations = MAX_VARIATIONS

    expanded_items = expand_dataset(seed_item, num_variations)
    all_items = [seed_item] + expanded_items

    logger.info(f"Total items: {len(all_items)}")

    if input("\nCreate dataset? (y/n): ").strip().lower() in ('y', 'yes'):
        create_opik_dataset(dataset_name, all_items)


if __name__ == "__main__":
    main()
