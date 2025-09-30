from agents.planning_agent import run_planning_agent

def main():
    prompt = input("🧠 Describe your 3D scene: ").strip()
    if not prompt:
        print("❌ Prompt is empty.")
        return

    print("🔄 Running agent pipeline...")
    result = run_planning_agent(prompt)
    print("✅ Done:", result)

if __name__ == "__main__":
    main()
