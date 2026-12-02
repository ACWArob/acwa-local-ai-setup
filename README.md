# Local AI on a 24 GB Mac

This is a reproducible slice of a setup built on a 24 GB M4 Pro. Kotrai routes routine reading, extraction, and drafts to local Gemma. Claude and Codex handle longer or tool-heavy work, with DeepSeek and Ergo available as alternate routes. Ask local sends the current message directly to the local model.

Load one model at a time in LM Studio. Use Gemma E4B for quick jobs and try Gemma 4 12B for deeper work when memory allows. Use the runtime's estimated load size and macOS memory pressure to decide whether a model fits. Run `bin/kotrai-focus --dry-run` to see which apps focus mode would quit. Running it without the flag also attempts to shut down iOS simulators.

The local agent design uses ACP to operate inside the thread's project directory. Reads can run directly within that scope. Ask for approval before writes, shell actions, or external effects. A trusted tool wrapper can retrieve credentials from macOS Keychain and use them internally, returning only the result to the model. The included ACP harness requires a compatible adapter supplied separately and cancels permission requests. Run it only with an isolated adapter and account.

## Results

| Historical test | Gemma 4 12B | Qwen 3.5 9B |
|---|---:|---:|
| Non-coding tasks | 72/100 | 50/100 |
| Simulated agent, unconstrained | 21/30 | 17/30 |
| Simulated agent, constrained | 27/30 | 18/30 |
| Papers passing every check | 1/6 | 0/6 |
| Delegation, single-pass baseline | 6/10 | 2/10 |

Full-suite scores come from saved transcripts. The public fixtures contain 22 non-coding scenarios, 30 simulated tasks, six paper prompts, and three delegation jobs. Scores on the screened subsets will have different denominators. The graders measure explicit constraints and completeness.

## Reproduce

Install Python 3.10+ and serve LM Studio on localhost port 1111. Load the model whose ID you pass below. The recorded runs used `huihui-gemma-4-12b-it-qat-unquantized-abliterated` and `huihui-qwen3.5-9b-abliterated`.

```sh
cd suite100
for grader in grade.py agentsim/grade.py papers/grade.py delegate/grade.py; do
  python3 "$grader" --selftest || exit
done

MODEL=huihui-gemma-4-12b-it-qat-unquantized-abliterated
python3 run.py "$MODEL"
python3 agentsim/run.py "$MODEL"
python3 agentsim/run.py "$MODEL" --constrain
python3 papers/run.py "$MODEL"
python3 delegate/run.py --baseline "$MODEL"
python3 report.py
```

To test delegation, run `python3 delegate/run.py MANAGER WORKER --phase plan`, then repeat with `--phase work` and `--phase merge`. Load the manager for plan and merge and the worker for work. For the live smoke test, use Node.js and run `node agent-live/run.mjs /path/to/acp-agent.mjs` from the repo root.

## What's next

Add synthetic replacements for the withheld fixtures, rerun both model baselines, and record model build, memory settings, and scores together. Package a standalone approval-aware ACP adapter so the live harness is easier to reproduce.
