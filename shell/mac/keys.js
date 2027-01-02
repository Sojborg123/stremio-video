// Use the page's keyboard focus. The Windows global hotkey is deliberately absent.
addEventListener('keydown', e => {
    if (e.key.toLowerCase() !== 'e' || e.repeat || e.metaKey || e.ctrlKey || e.altKey ||
        !location.hash.startsWith('#/player/') || e.target.closest?.('input, textarea, [contenteditable]')) return;
    e.preventDefault();
    e.stopPropagation();
    window.stremioVideo.ask('macKey');
}, true);
