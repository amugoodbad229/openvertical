# Fireworks Ultra-fast Buildathon

**Deadline: December 21, 2026 at 04:59 UTC / 13:59 JST (December 20 at 8:59 p.m. PST).** Upload and submit before the cutoff. Follow the [official rules](https://ultra-fast-buildathon.fireworks.ai/rules) and [submission guide](https://ultra-fast-buildathon.fireworks.ai/what-to-submit).

## Submit

- **Project:** OpenVertical.
- **Overview (under 180 characters):** OpenVertical is an AI engineer for hardware teams: it designs, routes, simulates and verifies CAD, PCB and physics in one workbench, so you see which design passes and why.
- **Public repository:** https://github.com/amugoodbad229/openvertical
- **Builder details:** List each contributor, choose Indie or Startup, and confirm the coding agent and Nexus model category (open only or open + closed). For this entry, the track is **Indie**, the coding agent was **Codex inside T3 Code**, and the Nexus option was **Nexus Auto through ChatGPT** under **Open + closed**. The builder used ChatGPT only and did not select individual models. Teams can have up to five builders. Each must register individually and receive approval.
- **Eligibility:** The project must have started during the December 14–20 build period and used Nexus for meaningful work. Disclose any substantial prior work, what was built during the event, third-party contributions and material AI assistance. Do not assume a commit date proves when work began.
- **Demo:** Record yourself explaining the project and running real input. Aim for four minutes; the recording stops at five. The launch film is not this demo. Do not use an AI voice or substitute a generated video for the recording.
- **Private proof, per builder:** Enter the registered Nexus Account ID and a note explaining a specific real Nexus task. Upload Analytics → Usage showing build-week dates, tokens and models, plus Savings showing the latest seven days of savings and spend. Keep the account ID visible, hide email, keys and billing details, and do not put the screenshots on GitHub.
- **Profiles and confirmation:** Provide LinkedIn, X and Discord profiles, or mark each account you do not have as absent. You do not need to post on all three; these are profile fields in the form. Each builder confirms readiness; one submits the entry. Keep the submitted links available through judging.

Material AI assistance: Codex/T3 Code helped implement and test OpenVertical, draft documentation, and produce the separate launch trailer with the Cinetic Studio and Cinematic Shot workflows. The builder reports a **$20 ChatGPT subscription** and a **Claude subscription for this month**. They used **Nexus Auto through ChatGPT** without choosing individual models; they report that they did not hit a quota limit, including at maximum settings. This is the builder's reported experience. See the [third-party notices](THIRD_PARTY_NOTICES.md) for external components.

## Record the demo in your own voice

1. **0:00–0:30 — Problem.** Say who compares mechanical, electrical and simulation results today and why it is hard to tell which design passed.
2. **0:30–1:20 — Design and Nexus.** Show OpenVertical and explain that the gateway connects one workbench to CAD, PCB, airflow and structural checks. Say: “I built this with Codex inside T3 Code. I used Nexus Auto through ChatGPT and did not select individual models.”
3. **1:20–3:10 — Live input and result.** Start the mounting-tab or grille study on screen, or open the already running local app and run a reference study from the terminal. Then open **CAD Study → Mounting tab** to orbit the solid and switch between structural, airflow and magnetic results. Open **Grille Study** and compare the 40 mm baseline with the 20 mm design at the same inlet speed. Say that this is a saved reference result if you did not just rerun it. Open **Simulations** and scrub the bread-tear replay to show the two fragments; identify it as a saved run.
4. **3:10–4:00 — Favorite Nexus feature.** Say: “My favorite feature about Fireworks Nexus is Nexus Auto. I did not have to select any models, and I did not worry about quota limits even after using it at maximum settings. I used it through ChatGPT with my $20 subscription.” Give one concrete build example, such as implementing and debugging the OpenVertical workbench and its CAD studies. Close with one limitation and the public repo.

Keep the narration in your own voice. The launch trailer has no narration and cannot replace this recording. A short screen run can use these commands from the repository root:

```sh
uv run --project envs/cad-ecad python -m backend.studies.mounting_tab
uv run --project envs/cad-ecad python -m backend.studies.grille_study
```

**Still to verify:** Actual Nexus usage, team registration, build-period eligibility and the human-recorded demo. The provider route and trailer do not establish eligibility.

## Judging

[Official rubrics](https://ultra-fast-buildathon.fireworks.ai/rubrics): Indie weights user value 40%, technical execution 30%, presentation 25% and documentation 5%. Startup weights business value 30%, market readiness 25%, technical execution 20%, presentation 20% and documentation 5%. Verified Nexus use is required, not a score for token volume.
