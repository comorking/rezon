// Comorking Lab · Консалтинг, ERP и корпоративная автоматизация · mail@comorking.pro
import { mkdir, writeFile } from "node:fs/promises";
import { spawn } from "node:child_process";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const [url, directory, browser] = process.argv.slice(2);
const profile = join(directory, "browser-profile");
await mkdir(profile, { recursive: true });
const child = spawn(browser, [
  "--headless=new", "--no-first-run", "--no-default-browser-check",
  "--disable-background-networking", "--disable-extensions",
  "--remote-debugging-port=0", "--user-data-dir=" + profile,
  "--window-size=1360,900", "about:blank",
], { windowsHide: true, stdio: ["ignore", "ignore", "pipe"] });

function endpoint() {
  return new Promise((resolve, reject) => {
    let log = "";
    const deadline = setTimeout(() => reject(new Error("Chromium DevTools did not start")), 12000);
    child.stderr.on("data", chunk => {
      log = (log + chunk).slice(-10000);
      const match = log.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)\//);
      if (match) { clearTimeout(deadline); resolve("http://127.0.0.1:" + match[1]); }
    });
    child.once("error", error => { clearTimeout(deadline); reject(error); });
    child.once("exit", code => { clearTimeout(deadline); reject(new Error("Chromium exit " + code + "\n" + log)); });
  });
}

let socket, capture;
try {
  const cdp = await endpoint();
  const tabs = await (await fetch(cdp + "/json/list")).json();
  socket = new WebSocket(tabs.find(tab => tab.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  const pending = new Map();
  let sequence = 0;
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    const task = pending.get(message.id);
    if (task) {
      pending.delete(message.id);
      clearTimeout(task.timer);
      if (message.error) task.reject(new Error(message.error.message));
      else task.resolve(message.result);
    }
  });
  function call(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      const timer = setTimeout(() => { pending.delete(id); reject(new Error(method + " timed out")); }, 12000);
      pending.set(id, { resolve, reject, timer });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  async function run(expression) {
    const reply = await call("Runtime.evaluate", { expression, returnByValue: true });
    if (reply.exceptionDetails) throw new Error(reply.exceptionDetails.exception?.description || reply.exceptionDetails.text);
    return reply.result.value;
  }
  async function until(expression, timeout = 10000) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
      if (await run(expression)) return;
      await delay(100);
    }
    throw new Error("Browser assertion timed out: " + expression + "\n" +
      (await run('document.body?.innerText?.slice(-900)') || ""));
  }
  async function fill(id, value) {
    await run('document.getElementById(' + JSON.stringify(id) + ').value=' + JSON.stringify(value));
  }
  async function click(selector) {
    await run('document.querySelector(' + JSON.stringify(selector) + ').click()');
  }
  async function image(name) {
    const { data } = await call("Page.captureScreenshot", { format: "png" });
    await writeFile(join(directory, name), Buffer.from(data, "base64"));
  }
  const recording = process.env.REZON_RECORD_DEMO === "1";
  const hold = seconds => recording ? delay(1000 * seconds) : Promise.resolve();
  if (recording) {
    await call("Emulation.setDeviceMetricsOverride", {width:1360,height:900,deviceScaleFactor:1,mobile:false});
    const encoder = spawn("ffmpeg", [
      "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", "15",
      "-vcodec", "mjpeg", "-i", "pipe:0", "-an", "-c:v", "libx264", "-preset", "veryfast",
      "-pix_fmt", "yuv420p", "-movflags", "+faststart", join(directory, "demo-draft.mp4"),
    ], {windowsHide:true, stdio:["pipe", "ignore", "pipe"]});
    let lastFrame, log = "", pipeError;
    encoder.stderr.on("data", data => { log += data; });
    encoder.stdin.on("error", error => { pipeError = error; });
    const finished = new Promise(resolve => {
      encoder.once("error", error => resolve({error}));
      encoder.once("exit", code => resolve({code}));
    });
    socket.addEventListener("message", event => {
      const message = JSON.parse(event.data);
      if (message.method !== "Page.screencastFrame") return;
      lastFrame = Buffer.from(message.params.data, "base64");
      call("Page.screencastFrameAck", {sessionId:message.params.sessionId}).catch(()=>{});
    });
    const frames = setInterval(() => {
      if (lastFrame && !pipeError && !encoder.stdin.writableNeedDrain) encoder.stdin.write(lastFrame);
    }, 1000 / 15);
    capture = async () => {
      clearInterval(frames);
      encoder.stdin.end();
      const outcome = await finished;
      if (outcome.code !== 0) throw outcome.error || new Error("Encoder: " + log);
    };
    await call("Page.startScreencast", {format:"jpeg",quality:88,maxWidth:1360,maxHeight:900,everyNthFrame:1});
  }
  const is = status => 'document.querySelector("#response").dataset.status===' + JSON.stringify(status) +
    ' && !document.querySelector("#ask button.primary").disabled';
  await call("Page.navigate", { url });
  await until('!!document.getElementById("ask")');
  await hold(2);
  await fill("question", "Можно ли использовать бюджетную оценку одним файлом для совместного RFI?");
  await hold(2);
  await click("#ask button.primary");
  await until(is("clarify"));
  await hold(4);
  await click('input[value="dbr"]');
  await click('input[value="tech"]');
  await fill("purpose", "rfi");
  await click("#ask button.primary");
  await until(is("gap"));
  await hold(6);
  await click("#escalate");
  await until('document.querySelector("#timeline").childElementCount===1');
  if(recording) await run('document.getElementById("case").scrollIntoView({block:"start"})');
  await hold(3);
  await click("#case summary");
  await fill("expert", process.env.REZON_BROWSER_EXPERT);
  await fill("expert-answer", "Тестовое разъяснение. Допустим один файл с раздельными разделами. По Техдирекции приложите финальный согласованный расчёт.");
  await hold(5);
  await click('#reply button[value="true"]');
  await until('document.querySelector("#timeline").childElementCount===2 && document.querySelector("#expert-panel").hidden');
  await hold(3);
  await run("window.scrollTo(0,0)");
  await fill("question", "Допустима одна общая бюджетная оценка двух дирекций?");
  await click("#ask button.primary");
  await until(is("quality") + ' && document.querySelector("#control-results").childElementCount===2');
  await run('window.scrollTo(0,0)');
  await image("browser-rfi.png");
  await hold(7);
  await fill("purpose", "nmc");
  await click("#ask button.primary");
  await until(is("confirmed") + ' && document.getElementById("answer").textContent.includes("другой цели")');
  await run('window.scrollTo(0,0)');
  await image("browser-nmc.png");
  await hold(8);
  process.stdout.write("PASS Chromium. Same question, one changed purpose, different result.\n");
} finally {
  try { if (capture) await capture(); }
  finally { socket?.close(); child.kill(); }
}
