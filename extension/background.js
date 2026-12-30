// Connects Zen to the native host and hands each request to the privileged part.
const HOST = "zen_bridge";
const FIRST_DELAY = 1000;
const MAX_DELAY = 60000;

let delay = FIRST_DELAY;
let connection = { connected: false, error: null };

function connect() {
  const port = browser.runtime.connectNative(HOST);
  connection = { connected: true, error: null };

  port.onMessage.addListener(async ({ id, method, params }) => {
    delay = FIRST_DELAY;
    const reply = await browser.zenBridge.call(method, params);
    port.postMessage({ id, ...reply });
  });

  port.onDisconnect.addListener(() => {
    connection = { connected: false, error: port.error ? port.error.message : null };
    setTimeout(connect, delay);
    delay = Math.min(delay * 2, MAX_DELAY);
  });
}

browser.runtime.onMessage.addListener(message =>
  message === "connection" ? Promise.resolve(connection) : undefined
);

connect();
