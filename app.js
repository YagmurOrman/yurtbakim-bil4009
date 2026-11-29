
const place = document.querySelector('select[name="place"]');
const asset = document.querySelector('select[name="asset"]');
if (place && asset) {
  const matchAssets = () => {
    for (const item of asset.options) {
      if (item.value) {
        item.hidden = item.disabled = item.dataset.place !== place.value;
      }
    }
    if (asset.selectedOptions[0]?.disabled) asset.value = '';
  };
  place.addEventListener('change', matchAssets);
  matchAssets();
  const form = place.closest('form');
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
    event.preventDefault();
    if (!navigator.onLine) {
      showError('İnternet bağlantısı yok. Bildirim gönderilmedi. Bağlantı geldiğinde aynı formdan tekrar deneyin.');
      return;
    }
    const button = form.querySelector('button');
    button.disabled = true;
    try {
      const response = await fetch(form.action, {
        method: 'POST',
        body: new FormData(form),
        signal: AbortSignal.timeout(15000)
      });
      if (response.ok && response.redirected) {
        window.location.assign(response.url);
        return;
      }
      const documentCopy = new DOMParser().parseFromString(await response.text(), 'text/html');
      showError(documentCopy.querySelector('main .heading p')?.textContent ||
        'Bildirim doğrulanamadı. Aynı formdan tekrar deneyin.');
    } catch {
      showError('Bağlantı kesildi veya zaman aşımına uğradı. Bildirimin kaydı doğrulanamadı. Aynı formdan tekrar deneyin.');
    } finally {
      button.disabled = false;
    }
  });
}
