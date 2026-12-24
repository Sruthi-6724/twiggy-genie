"""Genie in the terminal. Start the server first, then: python agent.py"""
import asyncio
from genie import Genie, env

PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}

def show_tool(name, args, ok, result):
    print(f"  [tool] {name} {args} -> {'ok' if ok else result}")

async def main():
    if not env("GROQ_API_KEY"): raise SystemExit("Add GROQ_API_KEY to the .env file")
    async with Genie(PROFILE) as genie:
        print("Genie: What would you like to eat? (type quit to exit)")
        while True:
            said = input("You: ").strip()
            if said.lower() == "quit": return
            if not said: continue
            out = await genie.say(said, on_tool=show_tool)
            if out["error"]: print(out["error"])
            if out["reply"]: print("Genie:", out["reply"])
            if out["preview"]:   # printed by code, so it always matches the real cart
                p = out["preview"]
                for i in p["items"]: print(f"  {i['quantity']} x {i['name']}  ₹{i['amount']}")
                over = " (over your budget)" if p["over_budget"] else ""
                print(f"  Total ₹{p['total']}{over}. Type yes to order.")

if __name__ == "__main__":
    asyncio.run(main())