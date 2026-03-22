document.addEventListener('DOMContentLoaded', function () {
  const langSwitch = document.querySelector('.lang-switch');
  if (!langSwitch) return;

  const options = Array.from(langSwitch.querySelectorAll('.lang-switch__option'));
  const initialLang = document.documentElement.lang || langSwitch.dataset.active || 'en';

  function updateSwitchUI(lang) {
    langSwitch.dataset.active = lang;
    options.forEach((option) => {
      const isActive = option.dataset.lang === lang;
      option.setAttribute('aria-pressed', isActive ? 'true' : 'false');
    });
  }

  updateSwitchUI(initialLang);

  options.forEach((option) => {
    option.addEventListener('click', () => {
      const targetLang = option.dataset.lang;
      if (!targetLang || targetLang === langSwitch.dataset.active) return;

      updateSwitchUI(targetLang);
      setTimeout(() => {
        window.location.href = `/set-language/${targetLang}`;
      }, 120);
    });

    option.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        option.click();
      }
    });
  });
});
