if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {
    console.warn('Merchant Scout offline mode is unavailable in this browser.');
  });
}
