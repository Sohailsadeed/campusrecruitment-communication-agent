"""Technical interview evaluator using OpenRouter Nemotron with local Ollama fallback."""
import logging
from typing import Optional

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from config import settings

logger = logging.getLogger(__name__)

_llm = None
_cached_key = None


def _get_llm():
    """Get LLM instance: Nemotron via OpenRouter, falling back to local Ollama."""
    global _llm, _cached_key
    import os
    from dotenv import dotenv_values

    # Dynamically re-read .env if key is updated
    env_vals = dotenv_values(str(settings.upload_dir.parent / ".env"))
    current_key = env_vals.get("OPENROUTER_API_KEY") or os.environ.get("OPENROUTER_API_KEY") or settings.openrouter_api_key

    if _llm is None or _cached_key != current_key:
        _cached_key = current_key
        if current_key and current_key.startswith("sk-"):
            logger.info("Using OpenRouter LLM: %s", settings.chat_model)
            _llm = ChatOpenAI(
                model=settings.chat_model,
                api_key=current_key,
                base_url=settings.openrouter_base_url,
                max_tokens=2048,
                temperature=0.7,
            )
        elif (getattr(settings, "llm_provider", "") or "").lower() == "groq" and (env_vals.get("GROQ_API_KEY") or settings.groq_api_key):
            logger.info("Using Groq LLM: %s", settings.groq_model)
            _llm = ChatOpenAI(
                model=settings.groq_model,
                api_key=env_vals.get("GROQ_API_KEY") or settings.groq_api_key,
                base_url=settings.groq_base_url,
                max_tokens=2048,
                temperature=0.7,
            )
        else:
            ollama_api_base = settings.ollama_base_url.rstrip("/")
            if not ollama_api_base.endswith("/v1"):
                ollama_api_base = f"{ollama_api_base}/v1"
            logger.info("OpenRouter key not found. Using local Ollama via OpenAI-compatible endpoint: %s at %s", settings.ollama_model, ollama_api_base)
            _llm = ChatOpenAI(
                base_url=ollama_api_base,
                api_key="ollama",
                model=settings.ollama_model,
                temperature=0.7,
            )
    return _llm


# ---------------------------------------------------------
# Schemas for LangChain Output Parsers
# ---------------------------------------------------------
class QuestionSchema(BaseModel):
    id: str = Field(default="q1", description="Identifier for the question, e.g., q1")
    text: str = Field(description="The interview question text")
    type: str = Field(
        default="behavioral",
        description="Type of question: behavioral, conceptual, or situational",
    )


class StarBreakdownSchema(BaseModel):
    situation: bool = Field(default=True, description="Did candidate set context/situation?")
    task: bool = Field(default=True, description="Did candidate define the objective/task?")
    action: bool = Field(default=True, description="Did candidate describe their specific implementation action?")
    result: bool = Field(default=True, description="Did candidate quantify or state concrete outcome/impact?")
    structure_feedback: str = Field(
        default="Good structure.",
        description="Coaching tip on STAR structure completeness",
    )


class EvaluationSchema(BaseModel):
    score: int = Field(
        default=7,
        description="Integer score between 1 and 10 evaluating the candidate's answer",
    )
    feedback: str = Field(
        default="Good response.",
        description="Constructive and actionable feedback explaining the score",
    )
    # 1. Technical Conciseness & Rambling Penalty
    conciseness_score: int = Field(
        default=8,
        description="Score between 1 and 10 for verbal conciseness and high signal-to-noise ratio",
    )
    rambling_detected: bool = Field(
        default=False,
        description="True if candidate rambled, looped circularly, or padded response unnecessarily",
    )
    rambling_critique: str = Field(
        default="Direct and well-paced delivery.",
        description="Specific critique explaining if/where candidate rambled or repeated themselves",
    )
    # 2. Jargon vs. Understanding Detection
    jargon_vs_understanding: str = Field(
        default="applied_intuition",
        description="One of: 'textbook_rote' (memorized definitions), 'balanced', or 'applied_intuition' (practical understanding with real-world context)",
    )
    applied_understanding_score: int = Field(
        default=8,
        description="Score between 1 and 10 evaluating whether the candidate explained the concept with practical intuition rather than memorized textbook definitions",
    )
    jargon_critique: str = Field(
        default="Demonstrated practical intuition.",
        description="Evaluation of whether explanation relied on textbook definitions or genuine practical grasp",
    )
    # 3. STAR Structure Breakdown
    star_breakdown: StarBreakdownSchema = Field(
        default_factory=StarBreakdownSchema,
        description="Breakdown of Situation, Task, Action, and Result coverage",
    )
    ideal_concise_script: str = Field(
        default="",
        description="An exemplary, high-impact 45-60 second verbal articulation of how a top student candidate should answer this question",
    )


class ReportSchema(BaseModel):
    total_score: int = Field(
        default=75,
        description="Overall interview score from 0 to 100",
    )
    avg_conciseness_score: int = Field(
        default=75,
        description="Average communication conciseness score (0-100)",
    )
    avg_understanding_score: int = Field(
        default=80,
        description="Average conceptual vs textbook understanding score (0-100)",
    )
    rambling_rate_percent: int = Field(
        default=0,
        description="Percentage of questions where rambling was detected",
    )
    strengths: list[str] = Field(
        default_factory=list,
        description="Key communication and technical strengths demonstrated during the interview",
    )
    weaknesses: list[str] = Field(
        default_factory=list,
        description="Areas for student candidate improvement",
    )
    summary: str = Field(
        default="",
        description="Executive summary of the student candidate's verbal articulation and interview readiness",
    )


# ---------------------------------------------------------
# Company Calibration Tiers & Prompts
# ---------------------------------------------------------
COMPANY_TIER_PROFILES = {
    "tier1_product": {
        "title": "FAANG & Tier-1 Product (Strong Fundamentals)",
        "tone_prompt": (
            "COMPANY CALIBRATION: FAANG & Tier-1 Product campus hiring (e.g. Google, Microsoft, Amazon).\n"
            "CANDIDATE LEVEL: Final-year student / fresher (0 years of industry experience).\n"
            "EMPHASIS: Depth on core CS fundamentals (data structures, algorithms and complexity, OS, DBMS, networks, OOP) "
            "explained clearly with reasoning and simple examples; how a well-known system works at a basic level."
        ),
        "fallbacks": [
            {"text": "Can you explain the difference between a process and a thread, and give a simple everyday example of when you would use each?", "type": "conceptual"},
            {"text": "How does a hash map store and find values so quickly, and what happens when two keys land in the same bucket?", "type": "conceptual"},
            {"text": "Walk me through what happens, step by step, when you type a website address into your browser and press Enter.", "type": "conceptual"},
            {"text": "Pick a project from your coursework or resume. What problem did it solve, how did you structure it, and what would you improve now?", "type": "behavioral"},
            {"text": "Why do we use indexes in a database, and can you explain one situation where adding an index might not help?", "type": "conceptual"},
        ],
    },
    "growth_startup": {
        "title": "High-Growth Startup (Practical Basics)",
        "tone_prompt": (
            "COMPANY CALIBRATION: High-Growth Startup campus hiring (e.g. Razorpay, Zepto, Swiggy).\n"
            "CANDIDATE LEVEL: Final-year student / fresher (0 years of industry experience).\n"
            "EMPHASIS: Practical fundamentals a fresher uses on day one: REST APIs, HTTP basics, SQL vs NoSQL at a basic level, "
            "Git, debugging approach, and explaining their own projects clearly."
        ),
        "fallbacks": [
            {"text": "What is a REST API? Explain it using a simple example, like a food ordering app.", "type": "conceptual"},
            {"text": "When would you choose a SQL database over a NoSQL database for a student project, and why?", "type": "conceptual"},
            {"text": "Tell me about a project you built. Which part was hardest, and how did you figure it out?", "type": "behavioral"},
            {"text": "How do you usually find and fix a bug in your code? Walk me through your steps.", "type": "conceptual"},
            {"text": "Explain what Git branches are and why a team uses them instead of everyone editing the same code.", "type": "conceptual"},
        ],
    },
    "enterprise_service": {
        "title": "Enterprise & Service-Based (Core Fundamentals)",
        "tone_prompt": (
            "COMPANY CALIBRATION: Service company campus hiring (e.g. TCS, Infosys, Wipro, Accenture, Cognizant).\n"
            "CANDIDATE LEVEL: Final-year student / fresher (0 years of industry experience).\n"
            "EMPHASIS: Textbook fundamentals asked in campus interviews: OOP pillars, basic SQL and normalization, "
            "SDLC phases, simple data structures, and clearly explaining a final-year or mini project."
        ),
        "fallbacks": [
            {"text": "Can you explain the four pillars of object-oriented programming with a simple real-life example for each?", "type": "conceptual"},
            {"text": "What is normalization in databases, and why do we normalize tables?", "type": "conceptual"},
            {"text": "What is the difference between an array and a linked list, and when would you prefer one over the other?", "type": "conceptual"},
            {"text": "Explain your final-year or mini project: what it does, the technologies you used, and your role in it.", "type": "behavioral"},
            {"text": "Can you briefly explain the phases of the software development life cycle?", "type": "conceptual"},
        ],
    },
    "early_seed": {
        "title": "Early-Stage Startup (Builder Basics)",
        "tone_prompt": (
            "COMPANY CALIBRATION: Early-stage startup hiring freshers or interns.\n"
            "CANDIDATE LEVEL: Final-year student / fresher (0 years of industry experience).\n"
            "EMPHASIS: Curiosity and learning ability: how they built side projects or hackathon apps, how a web app's "
            "frontend, backend and database fit together, and how they learn a new tool."
        ),
        "fallbacks": [
            {"text": "How do the frontend, backend and database of a simple web app talk to each other? Use one of your projects as the example.", "type": "conceptual"},
            {"text": "Tell me about something you built on your own or at a hackathon. Why did you build it and what did you learn?", "type": "behavioral"},
            {"text": "When you need to learn a new framework quickly, how do you go about it?", "type": "conceptual"},
            {"text": "What is the difference between authentication and authorization? Explain with a login example.", "type": "conceptual"},
            {"text": "If your app became slow when more users joined, what are the first simple things you would check?", "type": "conceptual"},
        ],
    },
}

# ---------------------------------------------------------
# Prompts & LCEL Chains
# ---------------------------------------------------------
_question_parser = JsonOutputParser(pydantic_object=QuestionSchema)
_question_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are an expert interviewer conducting a conversational mock interview for the position of {role}.\n\n"
            "INTERVIEW PHILOSOPHY:\n"
            "- The candidate is a STUDENT or FRESHER in campus placements with NO industry experience. Pitch every question at that level.\n"
            "- Ask about core concepts, fundamentals, and the candidate's own academic or personal projects. Test how clearly they explain.\n"
            "- NEVER ask about past jobs, production incidents, outages, on-call, managing stakeholders, leading teams, migrations, sprint planning, "
            "or 'tell me about a time at work'. NEVER assume they have shipped software to real users at scale.\n"
            "- Prefer 'What is...', 'How does... work', 'Explain... with an example', 'What is the difference between...', and 'Walk me through your project'.\n"
            "- Keep each question short (one or two sentences) and answerable in about one to two minutes of speech.\n"
            "- STRICT RULE: DO NOT ask the candidate to write code, provide syntax, or implement code blocks.\n\n"
            "TARGET FOCUS FOR THIS ROUND:\n"
            "{target_focus}\n\n"
            "COMPANY CALIBRATION PROFILE:\n"
            "{company_calibration}\n\n"
            "CRITICAL ANTI-REPETITION RULES:\n"
            "1. You MUST NOT repeat, rephrase, or overlap with any previously asked question listed below.\n"
            "2. Cover a different concept or a different part of the candidate's coursework/projects than earlier questions.\n"
            "3. Ask ONE clear, fresher-level question calibrated for the selected company tier.\n\n"
            "{format_instructions}",
        ),
        (
            "user",
            "Role: {role}\n"
            "Target Company: {target_company}\n\n"
            "Resume / Job Context:\n{resume_context}\n\n"
            "PREVIOUSLY ASKED QUESTIONS (DO NOT REPEAT):\n{asked_questions}\n\n"
            "Generate Question #{question_num} matching the target communication focus and company calibration tier.",
        ),
    ]
)

_evaluation_parser = JsonOutputParser(pydantic_object=EvaluationSchema)
_evaluation_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are an expert technical interviewer and communication coach evaluating a student / campus placement candidate's verbal answer.\n"
            "This interview explicitly measures VERBAL ARTICULATION, CONCISENESS, and CONCEPTUAL INTUITION.\n\n"
            "EVALUATE STRICTLY ACCORDING TO THESE 3 COMMUNICATION CRITERIA:\n\n"
            "1. TECHNICAL CONCISENESS & 'RAMBLING' PENALTY (CRITICAL):\n"
            "- Did the candidate deliver a high Signal-to-Noise response (45-75 seconds equivalent)?\n"
            "- Did they talk in circular loops, repeat the same point 2+ times in different words, or pad with empty filler phrases ('basically what I mean to say is', 'you know') because they were afraid to end on silence?\n"
            "- If rambling or circular repetition is present, set rambling_detected=True, heavily penalize conciseness_score (1-6), and explicitly state in rambling_critique where they should have stopped.\n\n"
            "2. JARGON VS. UNDERSTANDING DETECTION (TEXTBOOK VS. INTUITION):\n"
            "- Did the candidate recite textbook definitions verbatim (e.g. GeeksforGeeks/Wikipedia definitions of OOP, ACID, or algorithms) without practical depth? That is 'textbook_rote'.\n"
            "- Or did they explain the concept with real-world intuition, everyday analogies, or practical applied scenarios? That is 'applied_intuition'.\n"
            "- Score applied_understanding_score (1-10) and detail in jargon_critique.\n\n"
            "3. STAR METHOD & STRUCTURE BREAKDOWN:\n"
            "- For project, situational, or behavioral answers, verify the 4 pillars: Situation, Task, Action (what THEY specifically did), Result (concrete outcome/impact).\n"
            "- Mark true/false for each in star_breakdown and provide actionable structure_feedback.\n\n"
            "4. IDEAL CONCISE SCRIPT:\n"
            "- Write an ideal 45-60 second verbal script (ideal_concise_script) demonstrating how a stellar candidate would concisely articulate this answer without jargon overload or rambling.\n\n"
            "{format_instructions}",
        ),
        (
            "user",
            "Question: {question_text}\n"
            "Question Type: {question_type}\n"
            "Candidate's Answer: {answer}\n\n"
            "Resume Context:\n{resume_context}",
        ),
    ]
)

_report_parser = JsonOutputParser(pydantic_object=ReportSchema)
_report_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are an expert career coach evaluating a student candidate's technical interview communication report.\n"
            "Assess total score (0-100), average conciseness score (0-100), average applied understanding score (0-100), rambling rate (%), key communication strengths, constructive areas for improvement, and a student-tailored executive summary focusing on how clearly and concisely they articulate technical ideas.\n\n"
            "{format_instructions}",
        ),
        (
            "user",
            "Role: {role}\n\n"
            "Interview Session History:\n{questions_summary}\n\n"
            "Generate the final student-focused technical communication report.",
        ),
    ]
)

# 5 Communication-Centric Interview Stages
_STAGE_FOCUSES = [
    "1. Project Walkthrough: Ask the student to explain one academic, internship or personal project from their resume: the problem, how it works, and their own part in it.",
    "2. Core Concept Explanation: Ask the student to explain one fundamental concept relevant to the role (e.g. OOP, a data structure, a DBMS or OS idea) in simple words with an example.",
    "3. Difference Between Two Concepts: Ask the student to compare two related basics (e.g. process vs thread, SQL vs NoSQL, stack vs queue, HTTP vs HTTPS) and when to use each.",
    "4. How It Works: Ask the student to walk through how a familiar technology works at a basic level (e.g. what happens when you open a website, how login works, how a database query runs).",
    "5. Simple Problem-Solving Approach: Ask how they would approach a small, student-level problem (e.g. debugging their code, making a slow project page faster, choosing a data structure) without writing code.",
]

_DEFAULT_FALLBACKS = [
    {"text": "Can you walk me through one project from your resume: what it does, how it works, and what you built yourself?", "type": "behavioral"},
    {"text": "How would you explain what an API is to a friend who has never programmed?", "type": "conceptual"},
    {"text": "What is the difference between a stack and a queue? Give a real-life example of each.", "type": "conceptual"},
    {"text": "What happens, step by step, when you log in to a website with your username and password?", "type": "conceptual"},
    {"text": "If your program gives the wrong output, how do you go about finding the bug?", "type": "conceptual"},
]


async def generate_question(
    role: str,
    resume_context: str,
    questions_asked: list[dict],
    target_company: Optional[str] = None,
    company_tier: Optional[str] = "tier1_product",
) -> dict:
    """Generate a tailored interview question using LangChain LCEL calibrated for company tier."""
    asked_questions = "\n".join(
        f"- {q.get('text', '')}" for q in questions_asked
    ) or "None yet (this is the first question)."

    q_index = len(questions_asked)
    next_id = f"q{q_index + 1}"
    focus = _STAGE_FOCUSES[q_index % len(_STAGE_FOCUSES)]

    # Retrieve company tier calibration profile
    tier_key = company_tier if company_tier in COMPANY_TIER_PROFILES else "tier1_product"
    tier_profile = COMPANY_TIER_PROFILES[tier_key]
    calibration_text = tier_profile["tone_prompt"]
    tier_fallbacks = tier_profile.get("fallbacks", _DEFAULT_FALLBACKS)
    fallback_data = tier_fallbacks[q_index % len(tier_fallbacks)]

    default_fallback = {
        "id": next_id,
        "text": fallback_data["text"],
        "type": fallback_data["type"],
    }

    try:
        chain = _question_prompt | _get_llm() | _question_parser
        result = await chain.ainvoke(
            {
                "role": role,
                "target_company": target_company or "General Tech Company",
                "company_calibration": calibration_text,
                "target_focus": focus,
                "question_num": q_index + 1,
                "resume_context": resume_context or "No resume provided.",
                "asked_questions": asked_questions,
                "format_instructions": _question_parser.get_format_instructions(),
            }
        )
        return {
            "id": next_id,
            "text": str(result.get("text") or result.get("question") or default_fallback["text"]),
            "type": str(result.get("type") or default_fallback["type"]),
        }
    except Exception as exc:
        logger.warning("Dynamic question generation failed (%s). Using stage fallback.", exc)
        return default_fallback


async def evaluate_answer(
    question: dict, answer: str, resume_context: str
) -> dict:
    """Evaluate candidate answer using LangChain LCEL."""
    default_fallback = {
        "score": 6,
        "feedback": "Answer recorded. Continue to expand with specific examples and technical depth.",
    }

    try:
        chain = _evaluation_prompt | _get_llm() | _evaluation_parser
        result = await chain.ainvoke(
            {
                "question_text": question.get("text", "Interview question"),
                "question_type": question.get("type", "behavioral"),
                "answer": answer,
                "resume_context": resume_context or "General role context",
                "format_instructions": _evaluation_parser.get_format_instructions(),
            }
        )

        score = result.get("score")
        try:
            score = int(float(score))
        except (ValueError, TypeError):
            score = 7

        # Safely extract student communication metrics
        conciseness_score = result.get("conciseness_score")
        try:
            conciseness_score = int(float(conciseness_score))
        except (ValueError, TypeError):
            conciseness_score = 8

        applied_score = result.get("applied_understanding_score")
        try:
            applied_score = int(float(applied_score))
        except (ValueError, TypeError):
            applied_score = 8

        star = result.get("star_breakdown") or {}
        if not isinstance(star, dict):
            star = {
                "situation": True,
                "task": True,
                "action": True,
                "result": True,
                "structure_feedback": "Structure verified.",
            }

        return {
            "score": score if (1 <= score <= 10) else 7,
            "feedback": str(result.get("feedback") or default_fallback["feedback"]),
            "conciseness_score": max(1, min(10, conciseness_score)),
            "rambling_detected": bool(result.get("rambling_detected", False)),
            "rambling_critique": str(result.get("rambling_critique") or "Direct delivery without circular repetition."),
            "jargon_vs_understanding": str(result.get("jargon_vs_understanding") or "applied_intuition"),
            "applied_understanding_score": max(1, min(10, applied_score)),
            "jargon_critique": str(result.get("jargon_critique") or "Explained with practical intuition."),
            "star_breakdown": {
                "situation": bool(star.get("situation", True)),
                "task": bool(star.get("task", True)),
                "action": bool(star.get("action", True)),
                "result": bool(star.get("result", True)),
                "structure_feedback": str(star.get("structure_feedback") or "Good coverage of the STAR method."),
            },
            "ideal_concise_script": str(result.get("ideal_concise_script") or ""),
        }
    except Exception as exc:
        logger.warning("Answer evaluation failed (%s). Using fallback evaluation.", exc)
        return {
            **default_fallback,
            "conciseness_score": 7,
            "rambling_detected": False,
            "rambling_critique": "Crisp verbal articulation.",
            "jargon_vs_understanding": "applied_intuition",
            "applied_understanding_score": 7,
            "jargon_critique": "Solid conceptual understanding.",
            "star_breakdown": {
                "situation": True,
                "task": True,
                "action": True,
                "result": True,
                "structure_feedback": "Solid communication flow.",
            },
            "ideal_concise_script": "",
        }


async def generate_report(questions_asked: list[dict], role: str) -> dict:
    """Generate final interview scorecard and report using LangChain LCEL."""
    questions_summary = "\n".join(
        f"Q: {q.get('text', '')} | A: {q.get('answer', 'N/A')} | "
        f"Score: {q.get('score', 'N/A')} | Conciseness: {q.get('conciseness_score', 'N/A')}/10 | "
        f"Rambling: {'Yes' if q.get('rambling_detected') else 'No'} | "
        f"Understanding: {q.get('jargon_vs_understanding', 'applied')} | "
        f"Feedback: {q.get('feedback', 'N/A')}"
        for q in questions_asked
    ) or "No questions recorded."

    # Compute baseline metrics from per-question data if available
    total_q = max(1, len(questions_asked))
    calc_rambling_count = sum(1 for q in questions_asked if q.get("rambling_detected"))
    calc_rambling_rate = int((calc_rambling_count / total_q) * 100)
    calc_avg_conciseness = int(
        (sum(q.get("conciseness_score", 8) for q in questions_asked) / total_q) * 10
    )
    calc_avg_understanding = int(
        (sum(q.get("applied_understanding_score", 8) for q in questions_asked) / total_q) * 10
    )

    default_fallback = {
        "total_score": 75,
        "avg_conciseness_score": calc_avg_conciseness,
        "avg_understanding_score": calc_avg_understanding,
        "rambling_rate_percent": calc_rambling_rate,
        "strengths": ["Clear technical communication", "Direct explanations of core concepts"],
        "weaknesses": ["Could provide more concrete production examples and metrics"],
        "summary": "Completed the technical round with solid conceptual communication.",
    }

    try:
        chain = _report_prompt | _get_llm() | _report_parser
        result = await chain.ainvoke(
            {
                "role": role,
                "questions_summary": questions_summary,
                "format_instructions": _report_parser.get_format_instructions(),
            }
        )

        total_score = result.get("total_score")
        try:
            total_score = int(float(total_score))
        except (ValueError, TypeError):
            total_score = default_fallback["total_score"]

        avg_conciseness = result.get("avg_conciseness_score")
        try:
            avg_conciseness = int(float(avg_conciseness))
        except (ValueError, TypeError):
            avg_conciseness = calc_avg_conciseness

        avg_understanding = result.get("avg_understanding_score")
        try:
            avg_understanding = int(float(avg_understanding))
        except (ValueError, TypeError):
            avg_understanding = calc_avg_understanding

        rambling_rate = result.get("rambling_rate_percent")
        try:
            rambling_rate = int(float(rambling_rate))
        except (ValueError, TypeError):
            rambling_rate = calc_rambling_rate

        strengths = result.get("strengths") or default_fallback["strengths"]
        weaknesses = result.get("weaknesses") or default_fallback["weaknesses"]
        summary = result.get("summary") or default_fallback["summary"]

        return {
            "total_score": total_score,
            "avg_conciseness_score": max(0, min(100, avg_conciseness)),
            "avg_understanding_score": max(0, min(100, avg_understanding)),
            "rambling_rate_percent": max(0, min(100, rambling_rate)),
            "strengths": strengths if isinstance(strengths, list) else [str(strengths)],
            "weaknesses": weaknesses if isinstance(weaknesses, list) else [str(weaknesses)],
            "summary": str(summary),
        }
    except Exception as exc:
        logger.warning("Report generation failed (%s). Using fallback report.", exc)
        return default_fallback
