const place = document.querySelector('select[name="place"]');
const asset = document.querySelector('select[name="asset"]');
if (place && asset) {
  const form = place.closest('form');
  const matchAssets = () => {
    for (const item of asset.options) {
      if (item.value) item.hidden = item.disabled = item.dataset.place !== place.value;
    }
    if (asset.selectedOptions[0]?.disabled) asset.value = '';
  };
  place.addEventListener('change', matchAssets);
  matchAssets();
  const showError = message => {
    let error = form.querySelector('[role="alert"]');
    if (!error) {
      error = document.createElement('p');
      error.className = 'flash';
      error.setAttribute('role', 'alert');
      form.append(error);
    }
    error.textContent = message;
  };
  form.addEventListener('submit', async event => {
    // Native POST remains available in browsers without fetch/AbortController.
    if (!window.fetch || !window.AbortController) return;
    event.preventDefault();
    const button = form.querySelector('button');
    button.disabled = true;
    form.querySelector('[role="alert"]')?.remove();
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 25000);
    try {
      const response = await fetch(form.action, {
        method: 'POST',
        body: new FormData(form),
        credentials: 'same-origin',
        signal: controller.signal
      });
      if (response.ok && response.redirected && new URL(response.url).pathname.startsWith('/bildirim/')) {
        window.location.assign(response.url);
        return;
      }
      const documentCopy = new DOMParser().parseFromString(await response.text(), 'text/html');
      showError(documentCopy.querySelector('main .heading p')?.textContent ||
        'Bildirim doğrulanamadı. Aynı formdan tekrar deneyin.');
    } catch (error) {
      showError(error.name === 'AbortError' ?
        'Sunucu yanıtı zaman aşımına uğradı. Aynı formdan tekrar deneyin; kayıt yapıldıysa tekrarlanmaz.' :
        'Yerel sunucuya ulaşılamadı. Uygulamanın çalıştığını kontrol edip aynı formdan tekrar deneyin.');
    } finally {
      clearTimeout(timeout);
      button.disabled = false;
    }
  });
}
