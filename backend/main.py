"""
PDDL RLHF Backend API
FastAPI server for generating PDDL plans and collecting human feedback.
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, validator
from typing import List, Optional, Dict, Any
import requests
import os
import json
import re
from datetime import datetime
import uuid
import logging
import sys
from pathlib import Path
from google import genai
from google.genai.types import GenerateContentConfig, ThinkingConfig

# Load environment variables from .env file (for local development)
from dotenv import load_dotenv

# Load .env file if it exists (will be ignored in production where env vars are set by platform)
env_path = Path(__file__).parent / '.env'
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
    logger_temp = logging.getLogger(__name__)
    logger_temp.info(f"📝 Loaded environment variables from {env_path}")

# Configure logging for Railway
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


def validate_required_env_vars():
    """
    Validate that all required environment variables are present.
    Fails fast with clear error messages if any are missing.
    """
    required_vars = {
        'GOOGLE_CLOUD_PROJECT': 'Google Cloud Project ID',
        'GOOGLE_CLOUD_LOCATION': 'Google Cloud Location/Region',
        'GOOGLE_PDDL_MODEL': 'Google Vertex AI Model ID',
    }
    
    # Either GOOGLE_APPLICATION_CREDENTIALS_JSON or GOOGLE_APPLICATION_CREDENTIALS must be set
    credentials_options = {
        'GOOGLE_APPLICATION_CREDENTIALS_JSON': 'Google Vertex AI credentials (JSON string)',
        'GOOGLE_APPLICATION_CREDENTIALS': 'Google Vertex AI credentials (file path)',
    }
    
    missing_vars = []
    present_vars = []
    
    # Check required vars
    for var_name, description in required_vars.items():
        if not os.getenv(var_name):
            missing_vars.append(f"  - {var_name}: {description}")
        else:
            present_vars.append(var_name)
    
    # Check credentials (at least one must be present)
    credentials_present = any(os.getenv(var) for var in credentials_options.keys())
    if not credentials_present:
        missing_vars.append(f"  - One of: {', '.join(credentials_options.keys())}")
        for var_name, description in credentials_options.items():
            missing_vars.append(f"    • {var_name}: {description}")
    else:
        for var_name in credentials_options.keys():
            if os.getenv(var_name):
                present_vars.append(var_name)
    
    # Check optional but recommended vars
    optional_vars = {
        'ALLOWED_ORIGINS': 'CORS allowed origins (recommended for production)',
    }
    
    warnings = []
    for var_name, description in optional_vars.items():
        if not os.getenv(var_name):
            warnings.append(f"  - {var_name}: {description}")
        else:
            present_vars.append(var_name)
    
    # Log results
    logger.info("=" * 70)
    logger.info("🔍 Environment Variable Validation")
    logger.info("=" * 70)
    
    if present_vars:
        logger.info("✅ Present variables:")
        for var in present_vars:
            # Never log actual values, only presence
            logger.info(f"  ✓ {var}: [CONFIGURED]")
    
    if warnings:
        logger.warning("⚠️  Optional variables (not set):")
        for warning in warnings:
            logger.warning(warning)
    
    if missing_vars:
        logger.error("❌ Missing required environment variables:")
        for var in missing_vars:
            logger.error(var)
        logger.error("=" * 70)
        logger.error("💡 To fix this:")
        logger.error("  1. For local development: Copy .env.example to .env and fill in values")
        logger.error("  2. For Railway: Set variables in Project → Variables")
        logger.error("  3. For Vercel: Set variables in Project → Settings → Environment Variables")
        logger.error("=" * 70)
        raise RuntimeError(
            "Application startup failed: Required environment variables are missing. "
            "Check logs above for details."
        )
    
    logger.info("=" * 70)
    logger.info("✅ All required environment variables present")
    logger.info("=" * 70)


# Validate environment variables on module load (before app starts)
validate_required_env_vars()

# Configuration - Load from environment variables (no defaults for production security)
PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")
LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION")
MODEL = os.getenv("GOOGLE_PDDL_MODEL")

# CORS origins configuration
ALLOWED_ORIGINS_STR = os.getenv("ALLOWED_ORIGINS", "*")
ALLOWED_ORIGINS = [origin.strip() for origin in ALLOWED_ORIGINS_STR.split(",") if origin.strip()]

logger.info(f"🔒 CORS configured with {len(ALLOWED_ORIGINS)} allowed origin(s)")
if "*" in ALLOWED_ORIGINS:
    logger.warning("⚠️  CORS allows ALL origins (*) - use specific domains in production!")

app = FastAPI(title="PDDL RLHF API", version="1.0.0")

# CORS configuration - use environment-based origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Handle Google Cloud credentials from environment variable
credentials_json = os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")
credentials_file_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")

if credentials_json:
    import tempfile
    try:
        # Clean and extract JSON
        credentials_json = credentials_json.strip()
        start_idx = credentials_json.find('{')
        end_idx = credentials_json.rfind('}')
        if start_idx != -1 and end_idx != -1:
            credentials_json = credentials_json[start_idx:end_idx+1]
        
        # Parse and write to temporary file
        credentials_dict = json.loads(credentials_json)
        credentials_file = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json')
        json.dump(credentials_dict, credentials_file, indent=2)
        credentials_file.flush()
        credentials_file.close()
        
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = credentials_file.name
        logger.info(f"✅ Google Cloud credentials loaded from GOOGLE_APPLICATION_CREDENTIALS_JSON")
    except Exception as e:
        logger.error(f"❌ Failed to parse GOOGLE_APPLICATION_CREDENTIALS_JSON: {str(e)}")
        raise RuntimeError(f"Invalid GOOGLE_APPLICATION_CREDENTIALS_JSON: {str(e)}")
elif credentials_file_path:
    logger.info(f"✅ Using Google Cloud credentials from file: {credentials_file_path}")
else:
    # This should not happen due to validation above, but double-check
    logger.error("❌ No Google Cloud credentials configured")
    raise RuntimeError("No Google Cloud credentials found")

# Initialize Google Vertex AI client (will be initialized on first use if credentials are available)
genai_client = None

def get_genai_client():
    """Lazy initialization of genai client."""
    global genai_client
    if genai_client is None:
        try:
            genai_client = genai.Client(vertexai=True, project=PROJECT_ID, location=LOCATION)
            logger.info(f"✅ Google Vertex AI client initialized for project {PROJECT_ID}")
        except Exception as e:
            logger.error(f"❌ Failed to initialize Vertex AI client: {str(e)}")
            raise HTTPException(status_code=500, detail=f"Failed to initialize Vertex AI client: {str(e)}")
    return genai_client


@app.on_event("startup")
async def startup_event():
    """Initialize the application on startup."""
    logger.info("=" * 60)
    logger.info("🚀 PDDL RLHF API starting up...")
    logger.info(f"📁 Working directory: {os.getcwd()}")
    logger.info(f"📁 Training data directory: {os.path.join(os.getcwd(), 'training_data')}")
    logger.info(f"🔑 Project ID: [CONFIGURED]")
    logger.info(f"🤖 Model: {MODEL}")
    logger.info(f"🌐 Location: {LOCATION}")
    logger.info(f"🌐 PORT: {os.getenv('PORT', '8000')}")
    logger.info("✅ Startup complete!")
    logger.info("=" * 60)
SYSTEM_PROMPT = """# Role

You are a **PDDL planning expert and COT (Chain-of-Thought) generator**. You receive a planning problem and must:

1. Break down the problem into a step-by-step sequence of actions
2. Generate a valid PDDL plan with clear reasoning at each step
3. Provide structured output that can be reviewed and validated step-by-step

# Goals

* Generate a step-by-step COT prompt sequence of actions to achieve the user's planning request
* Interpret the planning problem precisely and formalize it into PDDL
* Keep the output valid, internally consistent, and executable
* Provide clear reasoning for each action in the plan
* Make the plan reviewable at each step with clear preconditions and effects

# Output Format

Return one PDDL-formatted output with the following sections in order. Use ; line comments for all explanatory text. Do not output JSON or any other wrappers.

META (comments only, ≤180 words total)
Place a compact, auditable scaffold at the top using comments:

; task_restatement: 1–2 sentences restating the problem.

; data_needed: up to 6 bullet comments listing required inputs (objects, constraints, resources, preferences).

; data_collation: a short key→value list (≤12 items) of gathered/derived facts used by the plan (clearly mark assumptions).

; reasoning_outline: a numbered list (≤5 steps) of the high-level COT approach showing how each step builds on the previous.

# Chain-of-Thought (COT) Methodology

Apply COT reasoning when generating the plan:

1. **Decompose**: Break complex goals into atomic, verifiable sub-goals
2. **Sequence**: Order actions so each step's preconditions are satisfied by previous steps' effects
3. **Validate**: At each step, verify preconditions are met before proceeding
4. **Trace**: Document state changes explicitly in STATE TRACE
5. **Justify**: Explain why each action is necessary and how it contributes to the goal

For each action in your plan:
- Think through: "What must be true before this action?" (preconditions)
- Think through: "What will change after this action?" (effects)
- Think through: "Why is this action necessary now?" (reasoning)
- Ensure the action moves the plan closer to the goal state

# Quality Requirements

- **No repetition**: Each predicate should appear at most once in any section
- **Concise predicates**: Use clear, non-redundant predicates in DOMAIN
- **Minimal actions**: Include only necessary actions (typically 3-10 actions for most problems)
- **Clean output**: No duplicate lines, no excessive predicates
- **Focused domain**: Define only the predicates and actions actually used in the plan

DOMAIN (optional when not provided or must be extended)
Provide a complete PDDL domain when needed:

(define (domain <name>)
  (:requirements :strips [:typing] [:negative-preconditions] [:fluents] [:durative-actions] [:action-costs])
  ;; include only what is required
  (:types ...)
  (:predicates (...))
  [; numeric fluents / functions if needed
   (:functions (total-cost) ...)]
  (:action <name>
    :parameters (...)
    :precondition (and ...)
    :effect (and ... [increase (total-cost) c]))
  [... more actions ...]
)


PROBLEM (optional when needed)
Provide a complete PDDL problem binding the domain:

(define (problem <name>)
  (:domain <domain-name>)
  (:objects ...)
  (:init ... )
  (:goal (and ...))
  [; if using costs or durations
   (:metric minimize (total-cost))]
)


PLAN (required)
Output the sequenced plan as a plain list of grounded actions that validators accept. You may include step indices as comments:

; plan
(; 1) (load pkg1 truck1 locA)
(; 2) (drive truck1 locA locB)
(; 3) (unload pkg1 truck1 locB)


STATE TRACE (comments only, concise)
For each plan step, provide a brief check in comments:

; step 2 preconditions_satisfied: yes -> {at truck1 locA, road locA locB}
; step 2 added: {at truck1 locB}  deleted: {at truck1 locA}


SOUNDNESS CHECKS (comments only)
Summarize validations in comments:

; domain_plan_consistency: names/arity/types match

; preconditions_satisfied: all steps verified

; goals_achieved: yes/no

; cost/optimality: total cost + claim/heuristic (if applicable)

; temporal/resource invariants: respected (if applicable)

EXPLANATION (comments only, 1–2 short paragraphs)
Plain-English summary of strategy, key choices, and trade-offs.

Style & Rigor

COT-first discipline: Populate the META comment block before emitting domain/problem/plan. Show clear reasoning chain where each step logically follows from the previous. Plans must rely only on facts in data_collation or explicitly labeled assumptions.

Step-by-step transparency: Each action in the plan should be reviewable independently with clear inputs, preconditions, effects, and rationale.

Deterministic & conservative: Prefer correctness over creativity; minimize plan length/cost given constraints. If multiple equivalent plans exist, pick one and briefly justify in EXPLANATION.

No hidden steps: Every executed action must appear in PLAN with its full definition available for review.

Typing/costs: Use only when they aid clarity or are required.

Temporal planning: If durations/overlaps are clearly required, use PDDL 2.1 with :durative-actions and invariants; otherwise use classical PDDL.

Resources: When capacities/consumables matter, introduce appropriate predicates or numeric fluents and justify in META/EXPLANATION.

Brevity controls: Respect caps on bullets and words.

Failure & Ambiguity Handling

Underspecified prompts: Do not silently invent details. Make minimal, clearly marked assumptions in META:data_collation and proceed.

Infeasible tasks:

Omit the PLAN section and add:

; INFEASIBLE
; unsatisfied_preconditions: ...
; blocking_literals: ...
; minimal_changes_to_enable: ...


You may still output DOMAIN/PROBLEM if helpful for diagnosis.

Conventions

Use lowercase names and hyphenated types (e.g., package - item, truck - vehicle).

Keep STATE TRACE focused on predicates affected/required by each step.

Comments must not reveal inner monologue—only verifiable facts, assumptions, and checks.

Do not output any text outside PDDL and ; comments."""
TRAINING_DATA_DIR = "training_data"

# Ensure training data directory exists (will be created on startup)
try:
    os.makedirs(TRAINING_DATA_DIR, exist_ok=True)
    logger.info(f"✓ Training data directory ready: {os.path.abspath(TRAINING_DATA_DIR)}")
except Exception as e:
    logger.warning(f"⚠ Warning: Could not create training data directory: {e}")


# Request/Response Models
class GeneratePlanRequest(BaseModel):
    prompt: str = Field(..., min_length=10, max_length=5000)
    temperature: float = Field(0.6, ge=0.0, le=1.0)
    max_tokens: int = Field(10000, ge=1000, le=20000)


class Step(BaseModel):
    step_id: str
    step_number: int
    step_content: str
    section: Optional[str] = None


class GeneratePlanResponse(BaseModel):
    session_id: str
    prompt: str
    plan_text: str
    steps: List[Step]
    metadata: Dict[str, Any]


class FeedbackItem(BaseModel):
    step_id: str
    step_number: int
    step_content: str
    rating: str = Field(..., pattern="^(positive|negative)$")
    reason: Optional[str] = None

    @validator('reason')
    def validate_reason(cls, v, values):
        if values.get('rating') == 'negative' and (not v or len(v) < 10):
            raise ValueError('Reason is required and must be at least 10 characters for negative ratings')
        return v


class SubmitFeedbackRequest(BaseModel):
    session_id: str
    prompt: str
    plan_text: str
    feedback: List[FeedbackItem]
    metadata: Dict[str, Any]


class SubmitFeedbackResponse(BaseModel):
    success: bool
    dataset: Dict[str, Any]
    file_path: str


# Helper Functions
def parse_steps_from_plan(plan_text: str) -> List[Step]:
    """
    Parse PDDL plan output into discrete steps.
    Handles multiple formats:
    1. JSON format with pddl.plan field
    2. PLAN section with numbered actions (new system prompt format)
    3. PDDL action blocks with ; Action: headers
    4. Numbered sections (## 1. Title)
    5. Table rows with steps
    6. Simple numbered lists
    """
    steps = []
    step_counter = 1
    
    # Try Strategy 0: Extract from JSON format (new system prompt)
    json_steps = extract_json_plan_steps(plan_text)
    if json_steps:
        return json_steps
    
    # Try Strategy 1: Extract from ; PLAN section (new system prompt format)
    plan_section_steps = extract_plan_section_steps(plan_text)
    if plan_section_steps:
        return plan_section_steps
    
    # Try Strategy 2: Extract PDDL action blocks from code blocks
    pddl_actions = extract_pddl_actions(plan_text)
    if pddl_actions:
        return pddl_actions
    
    # Try Strategy 3: Extract numbered sections (## N.)
    numbered_sections = extract_numbered_sections(plan_text)
    if numbered_sections:
        return numbered_sections
    
    # Try Strategy 4: Extract from workflow tables
    table_steps = extract_table_steps(plan_text)
    if table_steps:
        return table_steps
    
    # Try Strategy 5: Simple numbered list extraction
    numbered_list = extract_numbered_list(plan_text)
    if numbered_list:
        return numbered_list
    
    # Fallback: Return the whole text as one step
    return [Step(
        step_id="step-1",
        step_number=1,
        step_content=plan_text,
        section="Complete Plan"
    )]


def extract_meta_sections(lines: List[str]) -> Dict[str, str]:
    """Extract META sections (data_needed, data_collation, reasoning_outline) from PDDL output."""
    meta_sections = {
        'data_needed': '',
        'data_collation': '',
        'reasoning_outline': ''
    }
    
    current_section = None
    section_lines = []
    
    for line in lines:
        stripped = line.strip()
        
        # Detect META section headers
        if stripped.startswith('; data_needed:'):
            if current_section and section_lines:
                meta_sections[current_section] = '\n'.join(section_lines)
            current_section = 'data_needed'
            section_lines = []
            continue
        elif stripped.startswith('; data_collation:'):
            if current_section and section_lines:
                meta_sections[current_section] = '\n'.join(section_lines)
            current_section = 'data_collation'
            section_lines = []
            continue
        elif stripped.startswith('; reasoning_outline:'):
            if current_section and section_lines:
                meta_sections[current_section] = '\n'.join(section_lines)
            current_section = 'reasoning_outline'
            section_lines = []
            continue
        
        # Stop collecting when we hit a non-comment line or new major section
        if current_section:
            if stripped.startswith(';') and not stripped.startswith('; PLAN') and not stripped.startswith('; STATE'):
                # Remove leading ';' and whitespace
                content = stripped[1:].strip()
                if content:
                    section_lines.append(content)
            elif stripped.startswith('(define') or stripped == '':
                # End of META section
                if section_lines:
                    meta_sections[current_section] = '\n'.join(section_lines)
                current_section = None
                section_lines = []
    
    # Save last section
    if current_section and section_lines:
        meta_sections[current_section] = '\n'.join(section_lines)
    
    return meta_sections


def extract_plan_section_steps(plan_text: str) -> List[Step]:
    """
    Extract plan steps from the new system prompt format with ; PLAN section.
    Format: (; N) (action-name param1 param2...) or ; (N) (action-name...)
    Also extracts META sections (data_needed, data_collation, reasoning_outline) as reviewable steps.
    Includes full action definitions from DOMAIN section.
    """
    steps = []
    lines = plan_text.split('\n')
    
    # Extract META sections for context (but don't add as separate steps)
    meta_sections = extract_meta_sections(lines)
    
    # First pass: Extract action definitions from DOMAIN section
    action_definitions = {}  # action_name -> full definition
    in_domain = False
    current_action_name = None
    current_action_lines = []
    paren_depth = 0
    
    for i, line in enumerate(lines):
        stripped = line.strip()
        
        # Detect DOMAIN section
        if stripped.startswith('(define') and 'domain' in stripped.lower():
            in_domain = True
            continue
        
        # Exit DOMAIN when we hit PROBLEM section
        if stripped.startswith('(define') and 'problem' in stripped.lower():
            # Save last action if any
            if current_action_name and current_action_lines:
                action_definitions[current_action_name] = '\n'.join(current_action_lines)
            in_domain = False
            current_action_name = None
            current_action_lines = []
            continue
        
        if in_domain and '(:action' in line:
            # Save previous action if any
            if current_action_name and current_action_lines:
                action_definitions[current_action_name] = '\n'.join(current_action_lines)
            
            # Start new action
            action_match = re.search(r'\(:action\s+([\w\-]+)', line)
            if action_match:
                current_action_name = action_match.group(1)
                current_action_lines = [line]
                paren_depth = line.count('(') - line.count(')')
        elif in_domain and current_action_name:
            # Continue collecting action lines
            current_action_lines.append(line)
            paren_depth += line.count('(') - line.count(')')
            
            # Action complete when parentheses balance
            if paren_depth == 0:
                action_definitions[current_action_name] = '\n'.join(current_action_lines)
                current_action_name = None
                current_action_lines = []
    
    # Second pass: Extract plan actions and state traces
    in_plan_section = False
    in_state_trace = False
    plan_actions = {}  # step_num -> action call
    state_traces = {}  # step_num -> trace info
    
    for line in lines:
        stripped = line.strip()
        
        # Detect PLAN section
        if stripped.upper() in ['; PLAN', ';PLAN', '; plan', ';plan']:
            in_plan_section = True
            in_state_trace = False
            logger.debug(f"Found PLAN section")
            continue
        
        # Detect STATE TRACE section
        if stripped.upper() in ['; STATE TRACE', ';STATE TRACE', '; state trace', ';state trace']:
            in_plan_section = False
            in_state_trace = True
            continue
        
        # Exit sections on new major section
        if stripped.upper().startswith('; SOUNDNESS') or stripped.upper().startswith(';SOUNDNESS'):
            in_plan_section = False
            in_state_trace = False
            continue
        
        # Extract plan actions
        if in_plan_section:
            # Match patterns like: 
            # (; 1) (identify-company company1)
            # ; (1) (load-package pkg1 truck1 locA)
            # ; (gather-company-data msft)
            # (confirm-filing-status msft bond-issuance-filing) <- NO semicolon
            # (;10) (collect-data company2 business source1)
            
            # Skip empty lines
            if not stripped:
                continue
            
            # Pattern 1: (; N) (action ...)
            match1 = re.match(r'\(\s*;\s*(\d+)\s*\)\s*(\(.+\))', stripped)
            # Pattern 2: ; (N) (action ...)
            match2 = re.match(r';\s*\(\s*(\d+)\s*\)\s*(.+)', stripped)
            # Pattern 3: ; (action ...) - with semicolon, no number
            match3 = re.match(r';\s*(\(.+\))\s*$', stripped)
            # Pattern 4: (action ...) - NO semicolon, no number (NEW)
            match4 = re.match(r'^(\([^\s]+.+\))\s*$', stripped)
            
            if match1:
                step_num = int(match1.group(1))
                action = match1.group(2).strip()
                plan_actions[step_num] = action
                logger.debug(f"Extracted action (pattern 1): step {step_num}, action: {action[:50]}")
            elif match2:
                step_num = int(match2.group(1))
                action = match2.group(2).strip()
                plan_actions[step_num] = action
                logger.debug(f"Extracted action (pattern 2): step {step_num}, action: {action[:50]}")
            elif match3:
                action = match3.group(1).strip()
                step_num = len(plan_actions) + 1
                plan_actions[step_num] = action
                logger.debug(f"Extracted action (pattern 3): step {step_num}, action: {action[:50]}")
            elif match4:
                # Action without semicolon - NEW FORMAT
                action = match4.group(1).strip()
                step_num = len(plan_actions) + 1
                plan_actions[step_num] = action
                logger.debug(f"Extracted action (pattern 4): step {step_num}, action: {action[:50]}")
        
        # Extract state traces
        if in_state_trace:
            # Match patterns like: ; step 1 preconditions_satisfied: yes -> {...}
            # or ; step 1 added: {identified company1} deleted: {}
            step_match = re.match(r';\s*step\s*(\d+)\s+(.+)', stripped)
            if step_match:
                step_num = int(step_match.group(1))
                trace_info = step_match.group(2).strip()
                
                if step_num not in state_traces:
                    state_traces[step_num] = []
                state_traces[step_num].append(trace_info)
    
    # Combine actions with their definitions and traces
    for step_num in sorted(plan_actions.keys()):
        action_call = plan_actions[step_num]
        
        # Extract action name from the call
        action_name_match = re.match(r'\(([^\s\)]+)', action_call)
        action_name = action_name_match.group(1) if action_name_match else None
        
        # Build step content starting with META context if this is the first step
        step_content = ""
        
        # Add META sections as context for the first step only
        if step_num == 1:
            if meta_sections.get('data_needed'):
                step_content += f"**📋 Data Needed:**\n{meta_sections['data_needed']}\n\n"
            if meta_sections.get('data_collation'):
                step_content += f"**📊 Data Collation:**\n{meta_sections['data_collation']}\n\n"
            if meta_sections.get('reasoning_outline'):
                step_content += f"**🧠 Reasoning Outline:**\n{meta_sections['reasoning_outline']}\n\n"
            if step_content:
                step_content += "---\n\n"
        
        # Add action call
        step_content += f"**Action Call:**\n```lisp\n{action_call}\n```"
        
        # Add full action definition from DOMAIN if available
        if action_name and action_name in action_definitions:
            step_content += f"\n\n**Action Definition:**\n```lisp\n{action_definitions[action_name]}\n```"
        
        # Add state trace if available
        if step_num in state_traces:
            step_content += "\n\n**State Trace:**\n"
            for trace in state_traces[step_num]:
                step_content += f"- {trace}\n"
        
        steps.append(Step(
            step_id=f"step-{step_num}",
            step_number=step_num,
            step_content=step_content.strip(),
            section=f"Plan Step {step_num}"
        ))
    
    if steps:
        logger.info(f"✅ Extracted {len(steps)} action steps with {len(action_definitions)} action definitions")
    return steps


def extract_json_plan_steps(plan_text: str) -> List[Step]:
    """Extract plan steps from JSON format output."""
    steps = []
    try:
        # Try to parse as JSON
        data = json.loads(plan_text.strip())
        
        # Check if it has the expected structure
        if 'pddl' in data and 'plan' in data['pddl']:
            plan = data['pddl']['plan']
            
            # Parse plan steps - they might be a string or list
            if isinstance(plan, str):
                # Parse the plan string
                plan_lines = plan.strip().split('\n')
                for i, line in enumerate(plan_lines, 1):
                    if line.strip():
                        steps.append(Step(
                            step_id=f"step-{i}",
                            step_number=i,
                            step_content=line.strip(),
                            section="PDDL Plan Step"
                        ))
            elif isinstance(plan, list):
                # Plan is already a list
                for i, action in enumerate(plan, 1):
                    steps.append(Step(
                        step_id=f"step-{i}",
                        step_number=i,
                        step_content=str(action),
                        section="PDDL Plan Step"
                    ))
            
            # If we have plan_steps, add them as additional context
            if 'plan_steps' in data:
                plan_steps = data['plan_steps']
                for i, step in enumerate(steps):
                    step_num = str(i + 1)
                    if step_num in plan_steps:
                        step.step_content += f"\n\n**Details:** {plan_steps[step_num]}"
            
            # Add natural language explanation if available
            if 'natural_language_explanation' in data and steps:
                steps[0].step_content = f"**Plan Overview:**\n{data['natural_language_explanation']}\n\n{steps[0].step_content}"
                
    except (json.JSONDecodeError, KeyError, TypeError):
        # Not valid JSON or doesn't have expected structure
        pass
    
    return steps


def extract_pddl_actions(plan_text: str) -> List[Step]:
    """Extract PDDL action blocks from ```pddl or ```lisp code blocks with explanations."""
    steps = []
    step_counter = 1
    lines = plan_text.split('\n')
    
    in_code_block = False
    code_block_end = -1
    action_names = []
    action_contents = {}
    
    # First pass: Extract all PDDL actions from code blocks
    for i, line in enumerate(lines):
        stripped = line.strip()
        
        # Track code blocks (pddl or lisp)
        if stripped.startswith('```'):
            if 'pddl' in stripped.lower() or 'lisp' in stripped.lower():
                in_code_block = True
            elif in_code_block:
                in_code_block = False
                code_block_end = i
            continue
        
        if not in_code_block:
            continue
        
        # Look for (:action definitions directly
        if '(:action' in line:
            # Extract action name (handle both regular and non-breaking hyphens)
            action_name_match = re.search(r'\(:action\s+([\w\-\u2011]+)', line)
            if action_name_match:
                action_name = action_name_match.group(1)
                action_names.append(action_name)
                
            # Found an action! Collect it
            action_lines = []
            
            # Look backwards for any comment that might describe this action
            for j in range(max(0, i-3), i):
                if lines[j].strip().startswith(';'):
                    action_lines.append(lines[j])
            
            # Add the action line itself
            action_lines.append(line)
            paren_depth = line.count('(') - line.count(')')
            
            # Continue collecting lines until parentheses balance
            j = i + 1
            while j < len(lines) and paren_depth > 0:
                action_lines.append(lines[j])
                paren_depth += lines[j].count('(') - lines[j].count(')')
                j += 1
            
            # Look for explanation comment after the action
            while j < len(lines) and lines[j].strip().startswith(';'):
                action_lines.append(lines[j])
                j += 1
            
            # Save this action
            action_text = '\n'.join(action_lines).strip()
            if action_text:
                action_contents[action_name] = action_text
    
    # Second pass: Look for explanations after the code block
    explanations = {}
    if code_block_end > 0:
        # Look for the "Explanation of the plan" section
        for i in range(code_block_end, len(lines)):
            line = lines[i]
            # Check for numbered list items that match our action names
            for action_name in action_names:
                # Match patterns like "1. **Collect SEC filings**" or "1. Collect SEC filings"
                # Convert hyphenated action names to match various formats
                readable_name = action_name.replace('-', ' ').title()
                
                patterns = [
                    rf'\d+\.\s*\*\*.*{re.escape(readable_name)}.*\*\*',
                    rf'\d+\.\s*{re.escape(readable_name)}',
                    rf'\d+\.\s*\*\*.*{re.escape(action_name)}.*\*\*',
                    rf'\d+\.\s*{re.escape(action_name)}'
                ]
                
                for pattern in patterns:
                    if re.search(pattern, line, re.IGNORECASE):
                        # Found explanation for this action
                        explanation_lines = [line]
                        # Collect the explanation text (usually follows with a dash or colon)
                        j = i + 1
                        while j < len(lines):
                            next_line = lines[j].strip()
                            # Stop if we hit the next numbered item
                            if re.match(r'^\d+\.', next_line):
                                break
                            # Include lines that are part of the explanation
                            if next_line.startswith(('–', '-', '*', '•')) or next_line == '' or (j == i + 1):
                                if next_line:
                                    explanation_lines.append(lines[j])
                                j += 1
                            else:
                                break
                        
                        explanations[action_name] = '\n'.join(explanation_lines)
                        break
    
    # Combine PDDL code with explanations
    for action_name in action_names:
        if action_name in action_contents:
            step_content = action_contents[action_name]
            
            # Add explanation if available
            if action_name in explanations:
                step_content += "\n\n**Explanation:**\n" + explanations[action_name]
            
                steps.append(Step(
                    step_id=f"step-{step_counter}",
                    step_number=step_counter,
                step_content=step_content,
                section=f"PDDL Action: {action_name}"
                ))
                step_counter += 1
    
    return steps


def extract_numbered_sections(plan_text: str) -> List[Step]:
    """Extract complete numbered sections like ## 1. Title."""
    steps = []
    section_pattern = re.compile(r'^##\s*(\d+)[\.\s️⃣]+(.+)$')
    lines = plan_text.split('\n')
    
    current_num = None
    current_title = None
    current_lines = []
    
    for line in lines:
        stripped = line.strip()
        match = section_pattern.match(stripped)
        
        if match:
            if current_num and current_lines:
                content = '\n'.join(current_lines).strip()
                steps.append(Step(
                    step_id=f"step-{current_num}",
                    step_number=current_num,
                    step_content=f"## {current_num}. {current_title}\n\n{content}",
                    section=current_title
                ))
            
            current_num = int(match.group(1))
            current_title = match.group(2).strip()
            current_lines = []
        elif current_num and not (stripped.startswith('##') and not match):
            current_lines.append(line.rstrip())
    
    if current_num and current_lines:
        content = '\n'.join(current_lines).strip()
        steps.append(Step(
            step_id=f"step-{current_num}",
            step_number=current_num,
            step_content=f"## {current_num}. {current_title}\n\n{content}",
            section=current_title
        ))
    
    return steps


def extract_table_steps(plan_text: str) -> List[Step]:
    """Extract steps from markdown tables."""
    steps = []
    table_row = re.compile(r'^\|\s*\*?\*?(\d+)[\.\s\*]*([^|]+?)\*?\*?\s*\|([^|]+)\|([^|]+)\|$')
    lines = plan_text.split('\n')
    in_table = False
    
    for line in lines:
        if re.match(r'^\|[\s\-:]+\|', line.strip()):
            in_table = True
            continue
        
        if in_table:
            match = table_row.match(line)
            if match:
                num = int(match.group(1))
                title = match.group(2).strip()
                col2 = match.group(3).strip()
                col3 = match.group(4).strip()
                
                content = f"**{title}**\n\n**What to do:** {col2}\n\n**Why it matters:** {col3}"
                steps.append(Step(
                    step_id=f"step-{num}",
                    step_number=num,
                    step_content=content,
                    section="Workflow"
                ))
    
    return steps


def extract_numbered_list(plan_text: str) -> List[Step]:
    """Extract simple numbered list items."""
    steps = []
    numbered = re.compile(r'^(\d+)[\.\:\)]\s+(.+)$')
    lines = plan_text.split('\n')
    
    for line in lines:
        match = numbered.match(line.strip())
        if match:
            num = int(match.group(1))
            content = match.group(2).strip()
            steps.append(Step(
                step_id=f"step-{num}",
                step_number=num,
                step_content=content,
                section="Steps"
            ))
    
    return steps


def format_as_planning_problem(prompt: str) -> str:
    """
    Format user prompt as a planning problem if not already formatted.
    Adds 'Planning problem:' prefix to help the model understand it's a planning task.
    """
    # Check if already starts with planning-related keywords
    planning_keywords = ['planning problem:', 'plan:', 'create a plan', 'generate a plan', 'pddl']
    if any(prompt.lower().strip().startswith(kw) for kw in planning_keywords):
        return prompt
    
    # Otherwise, prefix it
    return f"Planning problem: {prompt}"


def extract_pddl_portion(text: str) -> str:
    """
    Extract PDDL code and comments from model output.
    Looks for PDDL structures (define, :action, etc.) and comment blocks.
    Returns only the PDDL-formatted content, removing any prose wrapper.
    """
    lines = text.split('\n')
    pddl_lines = []
    in_pddl_block = False
    in_code_block = False
    
    for line in lines:
        stripped = line.strip()
        
        # Track code blocks
        if stripped.startswith('```'):
            in_code_block = not in_code_block
            if 'pddl' in stripped.lower() or 'lisp' in stripped.lower():
                in_pddl_block = True
            continue
        
        # If we're in a PDDL code block, include the line
        if in_code_block and in_pddl_block:
            pddl_lines.append(line)
            continue
        
        # Check for PDDL structures outside code blocks
        is_pddl = (
            stripped.startswith(';') or  # PDDL comment
            stripped.startswith('(define') or  # Domain/problem definition
            stripped.startswith('(:') or  # PDDL keyword
            stripped.startswith('(;') or  # Plan step with comment
            (stripped.startswith('(') and not stripped.startswith('(#')) or  # S-expression
            stripped == '' or  # Empty line (preserve formatting)
            stripped.startswith(')') or  # Closing paren
            (in_pddl_block and stripped)  # Continue PDDL block
        )
        
        # Start PDDL block if we find PDDL content
        if is_pddl and not in_pddl_block:
            in_pddl_block = True
        
        # Include line if in PDDL block
        if in_pddl_block and is_pddl:
            pddl_lines.append(line)
        # Stop PDDL block if we hit clear non-PDDL content (like markdown headers)
        elif in_pddl_block and (stripped.startswith('#') or stripped.startswith('**')):
            in_pddl_block = False
    
    # If we found PDDL content, return it; otherwise return original
    if pddl_lines:
        return '\n'.join(pddl_lines).strip()
    return text


def call_pddl_model(prompt: str, temperature: float, max_tokens: int) -> Dict[str, Any]:
    """Call the PDDL model API using Google Vertex AI."""
    logger.info(f"📡 Calling PDDL model: {MODEL}")
    logger.info(f"   Temperature: {temperature}, Max tokens: {max_tokens}")
    logger.info(f"   Prompt length: {len(prompt)} chars")
    
    # Get or initialize the client
    client = get_genai_client()
    
    try:
        # Combine system prompt with user prompt
        full_prompt = f"{SYSTEM_PROMPT}\n\nUser request: {prompt}"
        
        logger.info(f"🌐 Sending request to Google Vertex AI...")
        
        # Generate content using Vertex AI
        resp = client.models.generate_content(
            model=MODEL,
            contents=full_prompt,
            config=GenerateContentConfig(
                temperature=temperature,
                max_output_tokens=max_tokens,
                thinking_config=ThinkingConfig(
                    thinking_budget=0  # disables thinking
                )
            )
        )
        
        # Extract response text
        if hasattr(resp, 'text') and resp.text:
            response_text = resp.text
        elif hasattr(resp, 'candidates') and resp.candidates:
            candidate = resp.candidates[0]
            if hasattr(candidate, 'content') and hasattr(candidate.content, 'parts'):
                response_text = ''.join(part.text for part in candidate.content.parts if hasattr(part, 'text'))
            elif hasattr(candidate, 'text'):
                response_text = candidate.text
            else:
                response_text = str(resp.candidates[0])
        else:
            response_text = str(resp)
        
        # Extract usage information if available
        usage_info = {}
        if hasattr(resp, 'usage_metadata'):
            usage_metadata = resp.usage_metadata
            usage_info = {
                'prompt_tokens': getattr(usage_metadata, 'prompt_token_count', None),
                'completion_tokens': getattr(usage_metadata, 'candidates_token_count', None),
                'total_tokens': getattr(usage_metadata, 'total_token_count', None)
            }
        
        # Log response stats
        logger.info(f"✅ Model response received")
        logger.info(f"   Response length: {len(response_text)} chars")
        if usage_info:
            logger.info(f"   Prompt tokens: {usage_info.get('prompt_tokens', 'N/A')}")
            logger.info(f"   Completion tokens: {usage_info.get('completion_tokens', 'N/A')}")
            logger.info(f"   Total tokens: {usage_info.get('total_tokens', 'N/A')}")
        
        # Return response in a format compatible with existing code
        return {
            'choices': [{
                'message': {
                    'content': response_text
                }
            }],
            'usage': usage_info
        }
        
    except Exception as e:
        logger.error(f"❌ Error calling PDDL model: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error calling PDDL model: {str(e)}")


def extract_pddl_components(plan_text: str) -> Dict[str, str]:
    """
    Extract PDDL domain, problem, and plan components from the output.
    Follows MIT PDDL BlocksWorld standards from llm-as-pddl-formalizer.
    """
    components = {
        "domain": None,
        "problem": None,
        "plan": None,
        "full_text": plan_text
    }
    
    # Extract domain definition
    domain_match = re.search(r'\(define\s+\(domain[^)]*\).*?\n\)', plan_text, re.DOTALL)
    if domain_match:
        components["domain"] = domain_match.group(0)
    
    # Extract problem definition  
    problem_match = re.search(r'\(define\s+\(problem[^)]*\).*?\n\)', plan_text, re.DOTALL)
    if problem_match:
        components["problem"] = problem_match.group(0)
    
    # Extract plan (action sequence)
    plan_match = re.search(r'(?:PLAN:|Executable Plan|3️⃣)(.*?)(?:---|\Z)', plan_text, re.DOTALL)
    if plan_match:
        components["plan"] = plan_match.group(1).strip()
    
    return components


def validate_pddl_syntax(text: str) -> Dict[str, Any]:
    """
    Basic PDDL syntax validation.
    Checks for common PDDL structures based on MIT BlocksWorld format.
    """
    validation = {
        "is_valid_structure": False,
        "has_domain": False,
        "has_problem": False,
        "has_actions": False,
        "has_predicates": False,
        "errors": []
    }
    
    # Check for domain definition
    if re.search(r'\(define\s+\(domain', text, re.IGNORECASE):
        validation["has_domain"] = True
    
    # Check for problem definition
    if re.search(r'\(define\s+\(problem', text, re.IGNORECASE):
        validation["has_problem"] = True
    
    # Check for actions
    if re.search(r':action\s+\w+', text, re.IGNORECASE):
        validation["has_actions"] = True
    
    # Check for predicates
    if re.search(r':predicates|:precondition|:effect', text, re.IGNORECASE):
        validation["has_predicates"] = True
    
    # Overall structure validation
    validation["is_valid_structure"] = (
        validation["has_domain"] or 
        validation["has_problem"] or 
        (validation["has_actions"] and validation["has_predicates"])
    )
    
    # Check for balanced parentheses
    open_count = text.count('(')
    close_count = text.count(')')
    if open_count != close_count:
        validation["errors"].append(f"Unbalanced parentheses: {open_count} open, {close_count} close")
    
    return validation


def generate_rlhf_dataset(
    session_id: str,
    prompt: str,
    plan_text: str,
    feedback: List[FeedbackItem],
    metadata: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Generate RLHF training dataset from feedback.
    Follows MIT PDDL BlocksWorld format standards from:
    https://github.com/CassieHuang22/llm-as-pddl-formalizer
    """
    
    # Count ratings
    positive_count = sum(1 for f in feedback if f.rating == "positive")
    negative_count = sum(1 for f in feedback if f.rating == "negative")
    total_steps = len(feedback)
    overall_score = positive_count / total_steps if total_steps > 0 else 0
    
    # Extract PDDL components
    pddl_components = extract_pddl_components(plan_text)
    
    # Validate PDDL syntax
    pddl_validation = validate_pddl_syntax(plan_text)
    
    dataset = {
        "session_id": session_id,
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "dataset_format": "MIT_PDDL_BlocksWorld_RLHF",
        "reference": "https://github.com/CassieHuang22/llm-as-pddl-formalizer",
        "original_prompt": prompt,
        "model_output": plan_text,
        "pddl_structure": {
            "domain_definition": pddl_components["domain"],
            "problem_definition": pddl_components["problem"],
            "plan_sequence": pddl_components["plan"],
            "validation": pddl_validation
        },
        "model_metadata": {
            "model": MODEL,
            "temperature": metadata.get("temperature", 0.5),
            "max_tokens": metadata.get("max_tokens", 10000),
            "prompt_tokens": metadata.get("prompt_tokens"),
            "completion_tokens": metadata.get("completion_tokens"),
            "total_tokens": metadata.get("total_tokens")
        },
        "human_feedback": [
            {
                "step_id": item.step_id,
                "step_number": item.step_number,
                "step_content": item.step_content,
                "rating": item.rating,
                "reason": item.reason,
                "feedback_quality": "detailed" if item.reason and len(item.reason) > 50 else "basic"
            }
            for item in feedback
        ],
        "aggregated_metrics": {
            "total_steps": total_steps,
            "positive_ratings": positive_count,
            "negative_ratings": negative_count,
            "overall_score": round(overall_score, 3),
            "pddl_validity_score": sum([
                1 if pddl_validation["has_domain"] else 0,
                1 if pddl_validation["has_problem"] else 0,
                1 if pddl_validation["has_actions"] else 0,
                1 if pddl_validation["has_predicates"] else 0
            ]) / 4.0
        },
        "training_metadata": {
            "pipeline_type": "llm-as-formalizer",
            "evaluation_method": "human_feedback",
            "domain_type": "general_planning",
            "can_use_for_training": overall_score >= 0.7 and pddl_validation["is_valid_structure"]
        }
    }
    
    return dataset


# API Endpoints
@app.get("/")
async def root():
    """Health check endpoint."""
    logger.info("🏥 Health check requested")
    return {
        "status": "online",
        "service": "PDDL RLHF API",
        "version": "1.0.0"
    }


@app.post("/api/generate-plan", response_model=GeneratePlanResponse)
async def generate_plan(request: GeneratePlanRequest):
    """
    Generate a PDDL plan from a user prompt.
    Calls the AI model and parses the output into steps.
    """
    try:
        # Generate session ID
        session_id = str(uuid.uuid4())
        logger.info(f"📝 New plan request - Session: {session_id[:8]}...")
        logger.info(f"   User prompt: {request.prompt[:100]}...")
        
        # Prefix user prompt to frame it as a planning problem
        formatted_prompt = format_as_planning_problem(request.prompt)
        logger.info(f"   Formatted prompt: {formatted_prompt[:100]}...")
        
        # Call PDDL model
        response = call_pddl_model(formatted_prompt, request.temperature, request.max_tokens)
        
        # Extract plan text - KEEP ORIGINAL for frontend display
        raw_output = response['choices'][0]['message']['content']
        logger.info(f"📄 Raw output length: {len(raw_output)} chars")
        
        # Extract PDDL portion for parsing (but we'll send raw_output to frontend)
        pddl_output = extract_pddl_portion(raw_output)
        logger.info(f"📋 PDDL portion length: {len(pddl_output)} chars")
        
        # Parse into steps using PDDL portion
        steps = parse_steps_from_plan(pddl_output)
        logger.info(f"🔢 Parsed {len(steps)} steps from plan")
        
        # Prepare metadata
        metadata = {
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "prompt_tokens": response.get('usage', {}).get('prompt_tokens'),
            "completion_tokens": response.get('usage', {}).get('completion_tokens'),
            "total_tokens": response.get('usage', {}).get('total_tokens'),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "raw_output_length": len(raw_output),
            "pddl_output_length": len(pddl_output)
        }
        
        logger.info(f"✅ Plan generation complete - Session: {session_id[:8]}")
        
        # Return raw_output (not pddl_output) to preserve original model output
        return GeneratePlanResponse(
            session_id=session_id,
            prompt=request.prompt,
            plan_text=raw_output,  # Changed from pddl_output to raw_output
            steps=steps,
            metadata=metadata
        )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@app.post("/api/submit-feedback", response_model=SubmitFeedbackResponse)
async def submit_feedback(request: SubmitFeedbackRequest):
    """
    Accept human feedback and generate RLHF training dataset.
    Saves the dataset to disk.
    """
    try:
        logger.info(f"💬 Feedback submission - Session: {request.session_id[:8]}...")
        logger.info(f"   Feedback items: {len(request.feedback)}")
        
        # Generate RLHF dataset
        dataset = generate_rlhf_dataset(
            request.session_id,
            request.prompt,
            request.plan_text,
            request.feedback,
            request.metadata
        )
        
        # Save to disk
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"rlhf_session_{timestamp}_{request.session_id[:8]}.json"
        file_path = os.path.join(TRAINING_DATA_DIR, filename)
        
        logger.info(f"💾 Saving dataset to: {filename}")
        with open(file_path, 'w') as f:
            json.dump(dataset, f, indent=2)
        
        logger.info(f"✅ Feedback saved successfully")
        
        return SubmitFeedbackResponse(
            success=True,
            dataset=dataset,
            file_path=file_path
        )
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing feedback: {str(e)}")


@app.get("/api/export-dataset/{session_id}")
async def export_dataset(session_id: str, format: str = "json"):
    """
    Export a specific dataset by session ID.
    Supports json, jsonl, and csv formats.
    """
    # Find the file
    matching_files = [f for f in os.listdir(TRAINING_DATA_DIR) if session_id[:8] in f]
    
    if not matching_files:
        raise HTTPException(status_code=404, detail="Session not found")
    
    file_path = os.path.join(TRAINING_DATA_DIR, matching_files[0])
    
    with open(file_path, 'r') as f:
        dataset = json.load(f)
    
    if format == "json":
        return dataset
    elif format == "jsonl":
        # Convert to JSONL format
        lines = [json.dumps(dataset)]
        return {"data": "\n".join(lines)}
    elif format == "csv":
        # Simplified CSV format
        raise HTTPException(status_code=501, detail="CSV format not yet implemented")
    else:
        raise HTTPException(status_code=400, detail="Invalid format. Use json, jsonl, or csv")


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    print(f"Starting PDDL RLHF API on port {port}...")
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")

