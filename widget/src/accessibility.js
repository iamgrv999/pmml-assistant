export function trapFocus(dialogEl) {
  const focusableElements = dialogEl.querySelectorAll(
    'a[href], button, textarea, input[type="text"], input[type="radio"], input[type="checkbox"], select'
  );
  if (focusableElements.length === 0) return () => {};
  
  const firstFocusableElement = focusableElements[0];
  const lastFocusableElement = focusableElements[focusableElements.length - 1];

  const handleKeyDown = (e) => {
    if (e.key === 'Tab') {
      if (e.shiftKey) {
        if (document.activeElement === firstFocusableElement) {
          lastFocusableElement.focus();
          e.preventDefault();
        }
      } else {
        if (document.activeElement === lastFocusableElement) {
          firstFocusableElement.focus();
          e.preventDefault();
        }
      }
    }
  };

  dialogEl.addEventListener('keydown', handleKeyDown);
  
  return () => {
    dialogEl.removeEventListener('keydown', handleKeyDown);
  };
}

export function createLiveRegion(container) {
  const liveRegion = document.createElement('div');
  liveRegion.setAttribute('aria-live', 'polite');
  liveRegion.setAttribute('aria-atomic', 'true');
  liveRegion.style.position = 'absolute';
  liveRegion.style.width = '1px';
  liveRegion.style.height = '1px';
  liveRegion.style.padding = '0';
  liveRegion.style.margin = '-1px';
  liveRegion.style.overflow = 'hidden';
  liveRegion.style.clip = 'rect(0, 0, 0, 0)';
  liveRegion.style.whiteSpace = 'nowrap';
  liveRegion.style.border = '0';
  container.appendChild(liveRegion);

  return function announce(message) {
    liveRegion.textContent = message;
  };
}

export function manageFocusOnOpen(dialogEl, previousFocus) {
  const focusableElements = dialogEl.querySelectorAll(
    'a[href], button, textarea, input[type="text"], input[type="radio"], input[type="checkbox"], select'
  );
  if (focusableElements.length > 0) {
    focusableElements[0].focus();
  } else {
    dialogEl.focus();
  }

  return function restoreFocus() {
    if (previousFocus && previousFocus.focus) {
      previousFocus.focus();
    }
  };
}
