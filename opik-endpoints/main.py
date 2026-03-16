import os
import re
import sys
import uuid
import subprocess
from pathlib import Path
from datetime import datetime
from fastapi import FastAPI, HTTPException, Form, BackgroundTasks, Header
from dotenv import load_dotenv

load_dotenv(override=True)

app = FastAPI(
    title="Agent Optimizer - Opik Endpoints",
    description="API for creating datasets and optimizing agent prompts using Opik. Provides background job management for dataset generation and prompt optimization workflows.",
    servers=[{"url": "http://localhost:8001", "description": "Local development server"}],
    docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json"
)

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent


def generate_job_id(dataset_name: str) -> str | None:
    """Generate a unique job ID: {sanitized_dataset_name}_{timestamp}_{short_uuid}
    Returns None if sanitized name is empty."""
    sanitized_name = re.sub(r'[^a-zA-Z0-9_-]', '', dataset_name)
    if not sanitized_name:
        return None
    timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
    short_uuid = uuid.uuid4().hex[:4]
    return f"{sanitized_name}_{timestamp}_{short_uuid}"


def run_dataset_pipeline(
    job_id: str,
    dataset_name: str,
    system_prompt: str,
    user_input: str,
    function_call: str,
    expected_output: str,
    llm_response: str,
    num_variations: int
):
    from dataset_create import create_dataset_api
    create_dataset_api(
        dataset_name=dataset_name,
        system_prompt=system_prompt,
        user_input=user_input,
        function_call=function_call,
        expected_output=expected_output,
        llm_response=llm_response,
        num_variations=num_variations,
        job_id=job_id
    )
    log_file = PROJECT_ROOT / "logs" / f"job_{job_id}.log"
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    with open(log_file, "a", encoding="utf-8") as f:
        subprocess.run(
            [sys.executable, str(BASE_DIR / "optimizer.py"), "--dataset", dataset_name, "--job-id", job_id],
            stdout=f, stderr=subprocess.STDOUT, env=env, cwd=str(PROJECT_ROOT)
        )
        f.write("\nOptimization executed successfully.\nJob completed.\n")


@app.post("/agent-optimize")
async def agent_optimize_endpoint(
    background_tasks: BackgroundTasks,
    dataset_name: str = Form(...),
    system_prompt: str = Form(...),
    user_input: str = Form(...),
    function_call: str = Form(...),
    expected_output: str = Form(...),
    llm_response: str = Form(""),
    no_of_generations: int = Form(9, ge=1, le=9)
):
    logs_dir = PROJECT_ROOT / "logs"
    logs_dir.mkdir(exist_ok=True)

    job_id = generate_job_id(dataset_name)
    if not job_id:
        raise HTTPException(status_code=400, detail="Dataset name must contain at least one alphanumeric character, dash, or underscore.")

    background_tasks.add_task(
        run_dataset_pipeline,
        job_id=job_id,
        dataset_name=dataset_name,
        system_prompt=system_prompt,
        user_input=user_input,
        function_call=function_call,
        expected_output=expected_output,
        llm_response=llm_response,
        num_variations=no_of_generations
    )
    return {
        "status": "started",
        "dataset_name": dataset_name,
        "job_id": job_id,
        "message": f"Job started. Use GET /job-status with X-Job-ID={job_id} header to check progress."
    }


@app.get("/job-status")
async def get_job_status(job_id: str = Header(..., alias="X-Job-ID")):
    logs_dir = PROJECT_ROOT / "logs"
    job_log = logs_dir / f"job_{job_id}.log"

    if not job_log.exists():
        raise HTTPException(status_code=404, detail=f"No logs found for job '{job_id}'")

    prompt_file = PROJECT_ROOT / "logs" / f"prompt_{job_id}.txt"
    if prompt_file.exists():
        optimized_system_prompt = prompt_file.read_text(encoding="utf-8")
    else:
        optimized_system_prompt = "In progress..."

    return {
        "job_id": job_id,
        "optimized_system_prompt": optimized_system_prompt,
        "log": job_log.read_text(encoding="utf-8")
    }
