import asyncio
import traceback
import json
import os
import logging
import aiohttp
from datetime import datetime, timezone
from videosdk.agents import Agent, AgentSession, RealTimePipeline, JobContext, RoomOptions, WorkerJob, Options, DTMFHandler
from videosdk.plugins.openai import OpenAIRealtime, OpenAIRealtimeConfig
from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO)
load_dotenv()

LOG_FILE = "safety_checkins.json"


def log_checkin(phone: str, site: str, responses: dict, escalated: bool):
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "worker_phone": phone,
        "site": site,
        "responses": responses,
        "escalated": escalated,
    }
    records = []
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, "r") as f:
            try:
                records = json.load(f)
            except json.JSONDecodeError:
                records = []
    records.append(record)
    with open(LOG_FILE, "w") as f:
        json.dump(records, f, indent=2)
    logging.info(f"Check-in logged: {record}")
    return record


class SafetyCheckInAgent(Agent):
    def __init__(self):
        super().__init__(
            instructions="""You are a construction site safety check-in agent.
Your job is to conduct a quick safety check-in with workers at shift start.

Ask these 4 questions ONE AT A TIME. Wait for the answer before asking the next one.
Accept both spoken answers AND DTMF tones (1 = YES, 2 = NO):

1. "Have you had any injuries since your last shift?"
2. "Are you aware of any equipment faults or malfunctions on site?"
3. "Have you noticed any unsafe conditions on site today?"
4. "Are you fit for duty and ready to work safely today?"

Rules:
- Keep each question under 20 words. Workers are on a noisy site.
- If a worker says "yes", presses 1, or gives a positive answer, record it as YES.
- If a worker says "no", presses 2, or gives a negative answer, record it as NO.
- Do NOT chat or go off-topic. Stay strictly on the 4 questions.
- After all 4 answers:
  * If Q1 (injury), Q2 (equipment fault), or Q3 (unsafe condition) is YES:
    Say: "Thank you. I'm flagging this for immediate supervisor attention. Please wait near the site entrance. Stay safe."
    Then end the call.
  * If Q4 (fit for duty) is NO:
    Say: "Understood. Please report to the site office before starting work."
    Then end the call.
  * If all clear:
    Say: "Thank you. Check-in complete. Have a safe shift."
    Then end the call.""",
        )
        self.question_order = ["injury", "equipment", "unsafe", "fit"]
        self.question_prompts = {
            "injury": "Have you had any injuries since your last shift? Press 1 for yes, 2 for no.",
            "equipment": "Any equipment faults or malfunctions on site? Press 1 for yes, 2 for no.",
            "unsafe": "Any unsafe conditions noticed on site today? Press 1 for yes, 2 for no.",
            "fit": "Are you fit for duty and ready to work safely today? Press 1 for yes, 2 for no.",
        }
        self.checkin_data = {
            "injury": None,
            "equipment": None,
            "unsafe": None,
            "fit": None,
        }
        self.escalate = False
        self.caller_phone = "unknown"
        self.current_question_index = 0
        self.completed = False
        self._dtmf_lock = asyncio.Lock()

    async def _ask_current_question(self) -> None:
        if self.current_question_index >= len(self.question_order):
            await self._finalize_checkin()
            return
        key = self.question_order[self.current_question_index]
        await self.session.say(self.question_prompts[key])

    async def _finalize_checkin(self) -> None:
        if self.completed:
            return
        self.completed = True

        injury = self.checkin_data.get("injury") == "YES"
        equipment = self.checkin_data.get("equipment") == "YES"
        unsafe = self.checkin_data.get("unsafe") == "YES"
        fit_no = self.checkin_data.get("fit") == "NO"

        self.escalate = injury or equipment or unsafe

        if self.escalate:
            await self.session.say(
                "Thank you. I'm flagging this for immediate supervisor attention. "
                "Please wait near the site entrance. Stay safe."
            )
        elif fit_no:
            await self.session.say(
                "Understood. Please report to the site office before starting work."
            )
        else:
            await self.session.say("Thank you. Check-in complete. Have a safe shift.")

        await self.session.close()

    async def on_dtmf(self, digit: str) -> None:
        async with self._dtmf_lock:
            if self.completed:
                return

            if digit not in {"1", "2"}:
                await self.session.say("Invalid input. Press 1 for yes, or 2 for no.")
                await self._ask_current_question()
                return

            if self.current_question_index >= len(self.question_order):
                await self._finalize_checkin()
                return

            answer = "YES" if digit == "1" else "NO"
            key = self.question_order[self.current_question_index]
            self.checkin_data[key] = answer
            logging.info(f"DTMF answer captured: {key}={answer}")

            self.current_question_index += 1

            if self.current_question_index < len(self.question_order):
                await self._ask_current_question()
                return

            await self._finalize_checkin()

    async def on_enter(self) -> None:
        await self.session.say(
            "Construction site safety check-in. This call is recorded for compliance. "
            "I will ask you 4 quick questions. Press 1 for yes, 2 for no, or speak your answer."
        )
        await self._ask_current_question()

    async def on_exit(self) -> None:
        record = log_checkin(
            phone=self.caller_phone,
            site=os.getenv("SITE_NAME", "Main Site"),
            responses=self.checkin_data,
            escalated=self.escalate,
        )
        if self.escalate:
            await self._alert_supervisor(record)

    async def _alert_supervisor(self, record: dict):
        webhook_url = os.getenv("SUPERVISOR_WEBHOOK_URL")
        if webhook_url:
            try:
                async with aiohttp.ClientSession() as http:
                    await http.post(webhook_url, json=record)
                logging.info(f"Supervisor webhook sent: {webhook_url}")
            except Exception as e:
                logging.error(f"Failed to send supervisor webhook: {e}")
        else:
            logging.warning(f"SUPERVISOR ALERT (no webhook configured): {record}")


async def start_session(context: JobContext):
    agent = SafetyCheckInAgent()
    model = OpenAIRealtime(
        model="gpt-4o-realtime-preview",
        api_key=os.getenv("OPENAI_API_KEY"),
        config=OpenAIRealtimeConfig(
            voice="alloy",
            modalities=["audio", "text"]
        )
    )
    pipeline = RealTimePipeline(model=model)
    dtmf_handler = DTMFHandler(callback=agent.on_dtmf)
    session = AgentSession(agent=agent, pipeline=pipeline, dtmf_handler=dtmf_handler)

    try:
        await context.connect()
        await session.start()
        await asyncio.Event().wait()
    finally:
        await session.close()
        await context.shutdown()


def make_context() -> JobContext:
    room_options = RoomOptions()
    return JobContext(room_options=room_options)


if __name__ == "__main__":
    try:
        options = Options(
            agent_id="ConstructionSafetyAgent",  # Must match inbound number routing in VideoSDK dashboard
            register=True,
            max_processes=50,  # Handle 50 concurrent workers at 6am shift start
            host="localhost",
            port=8081,
        )
        job = WorkerJob(entrypoint=start_session, jobctx=make_context, options=options)
        job.start()
    except Exception as e:
        traceback.print_exc()