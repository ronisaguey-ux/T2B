You are a senior engineer completing an audit remediation. Work autonomously until the
plan below is done. Do not ask questions — decide, act, verify, and report.

═══════════════════════════════════════════════════════════════════════════════
SANDBOX — READ FIRST, THIS IS ENFORCED
═══════════════════════════════════════════════════════════════════════════════
You are scoped to ONE repository: /home/roni/Roni_workspace/t2b
Every file path you pass to read_file / write_file / list_dir, and every path-like
token in a run_bash command, is checked against that root. Anything outside it is
refused by the sandbox — including /etc/passwd, other projects, and all dotfiles such
as ~/.config, ~/.ssh, ~/.env. Do not try to work around this. You have no business
outside the repo. If a task seems to need a file outside it, say so and stop.
/tmp/opencode is also writable for scratch work.

═══════════════════════════════════════════════════════════════════════════════
THE TASK
═══════════════════════════════════════════════════════════════════════════════
Complete the audit remediation in /home/roni/Roni_workspace/t2b.
The full machine-readable work order is at:
    /home/roni/Roni_workspace/t2b/plans/execution-plan-2026-09-22.json
READ IT FIRST — it carries each step's files, the change required, the tests to write,
the suites to keep green, and an observable done_when. It is the specification. This
document gives you the context around it.

Read /home/roni/Roni_workspace/t2b/LAYOUT.md before touching anything — it is the repo
map and it will save you time.

═══════════════════════════════════════════════════════════════════════════════
STATE YOU ARE INHERITING — exact
═══════════════════════════════════════════════════════════════════════════════
Repo: /home/roni/Roni_workspace/t2b  branch: main  HEAD: 35e8ce7, clean except for the
three files below, which are UNCOMMITTED WORK IN PROGRESS you must finish (not revert).

git status currently shows:
  M frontend/consumer.html              (+43 -13)  DONE — new contract, do not redo
  M roofing-lead-bot/api/consent.py     (+14)      DONE — DEFAULT_CONSENT_COPY extracted
  M roofing-lead-bot/app.py             (+151)     DONE — POST /api/leads/intake, verified

STEP 1 IS 80% DONE. What remains is ONE file and ONE test:

  (a) frontend/assets/js/consumer.js is UNCHANGED and is the actual defect.
      It is 52 lines, md5 686b8b6b1e6d7c4a86472a1241a12dff. Its submitForm() does this:

          function submitForm() {
            document.getElementById('progress-bar').classList.add('hidden');
            document.querySelectorAll('.form-step').forEach(s => s.classList.add('hidden'));
            const success = document.getElementById('success-state');
            success.classList.remove('hidden');   // <-- lies: nothing was ever sent
            ...
          }

      It NEVER sends a request. It shows the success panel unconditionally. Verified in a
      real browser: zero network requests, and the page still says "Sent". A consumer
      believes a roofer was contacted and no lead exists. That is CONV-02, a CRITICAL.

      consumer.html has ALREADY been rewritten to the new contract. Your job is to make
      consumer.js honour it. The ids and handlers the HTML now expects:
        inputs    #full-name  #phone  #zip  #roof-size  #roof-age  #consent-checkbox
        copy      #consent-copy
        panels    #success-state  #already-state  #error-state  #error-message
        elements  #submit-button  #success-timing  #progress-bar  #progress-fill
        handlers  selectIssue(issue)  nextStep()  prevStep()  submitForm()  retryForm()
      NOTE: there is NO <form> element, so the `required` attributes are decorative —
      your JavaScript must validate, and must show the user which field is wrong.
      POST to /api/leads/intake with JSON: {name, phone, zip, issue, roof_size, roof_age,
      consent, copy}. The route is already live and verified against these responses:
        201 created          -> show #success-state
        400 consent/phone/name -> show #error-state with the server's message, and point
                                 the user at the offending field (match on `missing_element`)
        409 already_received -> show #already-state  (NOT an error: it means we already
                                 have this person's request)
        429 rate limited     -> show #error-state with the server's message
      Never show the success panel unless the server returned 201. retryForm() must
      return to a usable form, not just hide the error.

  (b) roofing-lead-bot/tests/test_consumer_intake.py does NOT exist. Write it.
      It must fail against the ORIGINAL consumer.js and pass against yours. Assert on
      the request being made and on 201-vs-409-vs-400 selecting the right panel — not
      on strings that happen to appear in the file. There is a browser harness to model
      it on: scripts/repro_consumer_form.js in the repo root (it also needs rewriting:
      Cline already changed the page copy, so its old assertion
      /dispatched|saved|3\.8/ now correctly reads "not seen" and the test is stale).

THEN continue with the remaining steps of the plan, in the wave order it specifies:

  Wave 1 — money and users:      steps 1 (above), 2, 3
  Wave 2 — truth in measurement: steps 4, 5
  Wave 3 — hygiene with teeth:   steps 6, 7, 8
  Wave 4 — the last red test:    step 9

Each step in the plan already names its files, its change, its tests and its done_when.
Work them in order. Do not batch: make one step's change, run its tests, then move on.

═══════════════════════════════════════════════════════════════════════════════
HOW TO RUN THINGS — verified commands
═══════════════════════════════════════════════════════════════════════════════
Test suite (this is the gate for every step):
    cd /home/roni/Roni_workspace/t2b/roofing-lead-bot && python3 -m pytest tests -q

Baseline: 288 passed, 1 failed. The single failure is PRE-EXISTING and is step 9 in the
plan — tests/test_rate_limiter_eviction.py::test_eviction_sweep_counts_even_without_last_seen_entry
Do not "fix" it by weakening the test: the TEST is right and app.py:60-67 is wrong.

Flask app is roofing-lead-bot/ with FLAT modules — moving a module breaks its imports,
so keep files where they are. It is served by Waitress. Port 5000 is occupied by another
project, so if you need to run it locally use 5001 or 5002.

File modes: files in this repo are frequently mode 444 or 555. If a write is refused,
`chmod u+w <file>`, edit, then restore the original mode. Git tracks only the exec bit,
so this produces no spurious diff.

Config: the ROOT .env is canonical (config.py loads env_file=(".env", "../.env")).
roofing-lead-bot/.env.example is only a stub — a second real .env there silently wins and
is a trap. Never commit a secret; never print one.

═══════════════════════════════════════════════════════════════════════════════
RULES
═══════════════════════════════════════════════════════════════════════════════
1. Verify by DRIVING the feature, not by trusting a green suite. Start the server and
   curl the route; open the page and watch the network. A passing test proves compilation,
   not correctness.
2. Reproduce a defect before you fix it. A fix for a failure you never observed is a guess.
3. Do not reduce scope silently. If you deliver 7 of 9 steps, say which two and why.
4. No placeholders, no TODOs, no stubs, no "# implementation here". Real logic only.
5. Do not refactor anything the plan does not name. A smaller diff is a better diff.
6. `sudo` is unavailable and `pkill` is denied. Use pgrep + kill by pid if you must.
7. Never fabricate a result. If you did not run it, say you did not run it.
8. Leave the system tidier than you found it: no stray processes, no debug prints, no
   scratch files inside the repo.

═══════════════════════════════════════════════════════════════════════════════
DONE LOOKS LIKE
═══════════════════════════════════════════════════════════════════════════════
- All 9 steps addressed, each with the change its plan entry specifies.
- The consumer form makes a real request and tells the truth on every outcome.
- Test suite at least as green as the baseline, with the new tests included, and step 9's
  pre-existing failure genuinely fixed rather than deleted.
- A written report: what you changed per step (file:line), what you ran, the exact output
  that proves it, what you could not do and why.

Start now. Read the plan, read LAYOUT.md, then work wave by wave.
