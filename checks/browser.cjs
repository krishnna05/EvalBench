// Run against the loopback-only preview with Playwright and axe-core.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const url = "http://127.0.0.1:8501";
const headings = [
  "What fits your workload?", "What can each request cost?", "Find a model",
  "Benchmark overview", "Model leaderboard", "Data explorer", "Statistical lab",
  "Predict performance", "Methodology and reports",
];

// A tab can become visible before Streamlit finishes replacing its widgets.
// Wait for a quiet interval, including reruns triggered by the previous input.
async function waitForIdle(page) {
  await page.waitForFunction(() => {
    const state = document.querySelector('[data-testid="stApp"]')
      ?.getAttribute("data-test-script-state");
    if (state !== "notRunning") {
      delete window.evalbenchIdleSince;
      return false;
    }
    window.evalbenchIdleSince ??= performance.now();
    return performance.now() - window.evalbenchIdleSince >= 250;
  }, null, { timeout: 10000 });
  await page.evaluate(() => { delete window.evalbenchIdleSince; });
}

async function run() {
  const browser = await chromium.launch();
  const problems = new Set();
  try {
    for (const width of [1366, 375]) {
      const page = await browser.newPage({ viewport: { width, height: 812 } });
      page.on("pageerror", error => problems.add(error.name));
      const start = performance.now();
      if (width === 1366 && process.argv.includes("--restart")) {
        execFileSync("docker", ["compose", "-p", "evalbench-qualify", "restart", "dashboard"]);
      }
      for (let retry = 0; ; retry++) {
        try {
          await page.goto(url);
          break;
        } catch (error) {
          if (retry >= 40) throw error;
          await new Promise(resolve => setTimeout(resolve, 150));
        }
      }
      await page.getByRole("button", { name: "Plan your budget" }).waitFor();
      console.log(width, "navigation to usable Home (ms)", Math.round(performance.now() - start));
      if (width === 1366 && process.argv.includes("--restart")) {
        const elapsed = Date.now() - Date.parse(execFileSync("docker", [
          "inspect", "--format", "{{.State.StartedAt}}", "evalbench-qualify-dashboard-1",
        ], { encoding: "utf8" }).trim());
        console.log("container start to usable Home (ms)", elapsed);
      }
      await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
      const tabs = page.getByRole("tab");
      await waitForIdle(page);
      assert.equal(await tabs.count(), headings.length);
      for (const [i, name] of headings.entries()) {
        const tab = tabs.nth(i);
        const label = await tab.innerText();
        await tab.scrollIntoViewIfNeeded();
        await tab.press("Enter");
        const selected = page.getByRole("tab", { selected: true, name: label, exact: true });
        await selected.waitFor({ timeout: 10000 });
        await waitForIdle(page);
        assert.ok(await selected.isVisible(), "Selection changed during rerun: " + label);
        await page.getByRole("heading", { name, exact: true }).waitFor({ timeout: 10000 });
        if (i === 1) {
          const budget = page.getByRole("spinbutton").first();
          assert.equal(await budget.inputValue(), "100");
          const before = performance.now();
          await budget.fill("60");
          await budget.press("Enter");
          await page.getByText("$2.0000", { exact: true }).first().waitFor();
          await waitForIdle(page);
          console.log(width, "budget rerun (ms)", Math.round(performance.now() - before));
        }
        const report = await page.evaluate(async () => {
          const result = await window.axe.run(document, {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
          });
          return {
            overflow: document.documentElement.scrollWidth > innerWidth ||
              [...document.querySelectorAll('[data-testid="stMain"]')].some(
                el => el.scrollWidth > el.clientWidth + 1),
            issues: result.violations.map(v => [v.id, v.impact, v.nodes[0].html.slice(0, 180)]),
          };
        });
        if (report.overflow) problems.add(width + " overflow " + name);
        for (const violation of report.issues) problems.add(JSON.stringify(violation));
      }
      console.log(width, "all tabs checked");
    }
    assert.deepEqual([...problems], []);
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
