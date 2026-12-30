// Connects Zen to the native host and hands each request to the privileged part.
const HOST = "zen_bridge";
const FIRST_DELAY = 1000;
const MAX_DELAY = 60000;

let delay = FIRST_DELAY;
let connection = { connected: false, error: null };

function connect() {
  const port = browser.runtime.connectNative(HOST);
  connection = { connected: true, error: null };

  port.onMessage.addListener(async ({ id, method, params, client, agent, gone }) => {
    delay = FIRST_DELAY;
    if (gone !== undefined) {
      return browser.zenBridge.endSession(gone);
    }
    const reply = await browser.zenBridge.call(method, params, { client, agent });
    try {
      port.postMessage({ id, ...reply });
    } catch (error) {
      console.error(error); // The helper program has ended meanwhile, so nobody waits for this answer.
    }
  });

  port.onDisconnect.addListener(() => {
    connection = { connected: false, error: port.error ? port.error.message : null };
    browser.zenBridge.endSession(null);
    setTimeout(connect, delay);
    delay = Math.min(delay * 2, MAX_DELAY);
  });
}

browser.runtime.onMessage.addListener(message =>
  message === "connection" ? Promise.resolve(connection) : undefined
);

connect();
