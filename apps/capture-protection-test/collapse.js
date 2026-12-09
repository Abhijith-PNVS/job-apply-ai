'use strict';

function createCollapseController(mainWindow, bubbleWindow, protectionController) {
  function isCollapsed() {
    return !bubbleWindow.isDestroyed() && bubbleWindow.isVisible();
  }

  function expand() {
    if (!bubbleWindow.isDestroyed()) bubbleWindow.hide();
    if (!mainWindow.isDestroyed()) {
      mainWindow.show();
      mainWindow.focus();
    }
  }

  function syncProtection() {
    if (bubbleWindow.isDestroyed()) throw new Error('Restore icon is unavailable.');
    const enabled = protectionController.getStatus().enabled;
    bubbleWindow.setContentProtection(enabled);
    if (bubbleWindow.isContentProtected() !== enabled) {
      throw new Error('Restore icon did not accept the capture protection setting.');
    }
  }

  function collapse() {
    try {
      syncProtection();
      mainWindow.hide();
      bubbleWindow.show();
      bubbleWindow.focus();
    } catch (error) {
      expand();
      throw error;
    }
  }

  function setProtection(enabled) {
    const status = protectionController.setProtection(enabled);
    try {
      syncProtection();
    } catch (error) {
      expand();
      throw error;
    }
    return status;
  }

  return { getStatus: protectionController.getStatus, setProtection, collapse, expand, isCollapsed };
}

module.exports = { createCollapseController };
