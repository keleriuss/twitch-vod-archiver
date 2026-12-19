// Adapt WebKitGTK's local message handler to the shared desktop UI.
(() => {
  'use strict';
  const events = new EventTarget();
  window.chrome = {webview: {
    postMessage(message) {
      window.webkit.messageHandlers.desktop.postMessage(
        typeof message === 'string' ? message : JSON.stringify(message));
    },
    addEventListener: events.addEventListener.bind(events)
  }};
  const decoder = new TextDecoder();
  window.receiveArchiveData = encoded => {
    const bytes = Uint8Array.from(atob(encoded), ch => ch.charCodeAt(0));
    const data = JSON.parse(decoder.decode(bytes));
    events.dispatchEvent(new MessageEvent('message', {data}));
  };
})();
