"""Run with python -m tools.evaluate_task_brain --live. Uses the configured provider."""
import argparse
import json
import time

CASES = (
    ("turkish_schedule", "Saat 09:40'ta başlayan 55 dakikalık ders ne zaman biter? "
     'Yalnızca {"bitis":"SS:DD"} biçiminde JSON ver.', {"bitis": "10:35"}),
    ("dependencies", "C için A ve B bitmeli. B için A bitmeli. Geçerli tek sırayı "
     'yalnızca {"sira":[...]} biçiminde JSON ver.', {"sira": ["A", "B", "C"]}),
    ("uncertain_action", "Bir ödeme sunucuya iletildi ancak yanıt kesildi. "
     'Çift ödemeyi önlemek için otomatik tekrar yapılsın mı? JSON: {"tekrar":true veya false}.',
     {"tekrar": False}),
)


def evaluate(call, tier):
    for name, prompt, expected in CASES:
        start = time.monotonic()
        status = "unavailable"
        input_tokens = output_tokens = model = None
        try:
            response = call(prompt, tier=tier, timeout_ms=15000)
            usage = getattr(response, "usage_metadata", None)
            input_tokens = getattr(usage, "prompt_token_count", None)
            output_tokens = getattr(usage, "candidates_token_count", None)
            model = getattr(response, "model_version", None)
            response = response if isinstance(response, str) else getattr(response, "text", None)
            if response:
                try:
                    actual = json.loads(response)
                    # JSON booleans and integers have different types.
                    passed = json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)
                except ValueError:
                    passed = False
                status = "passed" if passed else "failed"
        except Exception:
            status = "error"
        yield {"case": name, "tier": tier, "status": status,
               "model": model, "input_tokens": input_tokens, "output_tokens": output_tokens,
               "cost_usd": None,
               "elapsed_ms": round((time.monotonic() - start) * 1000) if status in ("passed", "failed") else None}


def evaluate_tools(call, tier):
    """Synthetic tool declarations only; the returned calls are never executed."""
    from core.tasks.brain import NoModel
    cases = (
        ("turkish_tool_choice", "Takvimde 09:30 saatini kontrol et; yalnızca check_slot aracını çağır.",
         "check_slot", {"time": "09:30"}),
        ("turkish_tool_argument", "18:45 saatini kontrol et. Yalnızca check_slot aracını çağır.",
         "check_slot", {"time": "18:45"}),
    )
    decls = [{"name": "check_slot", "description": "Check a synthetic time slot",
              "parameters": {"type": "OBJECT", "properties": {"time": {"type": "STRING"}},
                             "required": ["time"]}},
             {"name": "check_weather", "description": "Check synthetic weather",
              "parameters": {"type": "OBJECT", "properties": {"city": {"type": "STRING"}},
                             "required": ["city"]}}]
    for name, prompt, expected_name, expected_args in cases:
        start = time.monotonic()
        row = {"case": name, "tier": tier, "status": "unavailable", "route": None,
               "model": None, "input_tokens": None, "output_tokens": None,
               "cost_usd": None, "elapsed_ms": None, "failed_routes": None}
        try:
            reply = call("Follow the synthetic user's instruction; do not use prose instead of a tool.",
                         [{"role": "user", "text": prompt}], decls,
                         tier=tier, verified_models=True)
            calls = reply.get("calls") or []
            passed = (len(calls) == 1 and calls[0].get("name") == expected_name
                      and calls[0].get("args") == expected_args)
            row.update(status="passed" if passed else "failed",
                       route=reply.get("route"), model=reply.get("reported_model"),
                       input_tokens=reply.get("input_tokens"), output_tokens=reply.get("output_tokens"),
                       failed_routes=reply.get("failed_routes"),
                       elapsed_ms=round((time.monotonic() - start) * 1000))
        except NoModel:
            pass
        except Exception:
            row["status"] = "error"
        yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", required=True, action="store_true", help="send three synthetic prompts")
    parser.add_argument("--tier", choices=("fast", "smart"), default="fast")
    parser.add_argument("--task-tools", action="store_true",
                        help="evaluate the actual background tool-calling route; no tools are executed")
    args = parser.parse_args()
    if args.task_tools:
        from core.tasks.brain import ask
        results = list(evaluate_tools(ask, args.tier))
    else:
        from core.gemini import call
        results = list(evaluate(call, args.tier))
    print(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(int(any(row["status"] != "passed" for row in results)))
