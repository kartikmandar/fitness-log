"use strict";

const reviewFragment = window.location.hash;
if (/^#(?:routine-drafts|workout-swap-drafts)(?:\/[0-9a-f]{32})?$/.test(reviewFragment)) {
  const field = document.getElementById("login-review");
  field.value = reviewFragment;
  field.disabled = false;
}
