const notice = document.querySelector("#report-wait");
const seconds = document.querySelector("#report-seconds");
const unit = document.querySelector("#report-unit");
const submit = document.querySelector("#report-submit");
const ready = document.querySelector("#report-ready");
const deadline = Date.now() + Number(notice.dataset.retryAfter) * 1000;

submit.disabled = true;
notice.focus();

function updateRetryTime() {
  const remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
  if (remaining === 0) {
    const noticeHadFocus = document.activeElement === notice;
    notice.hidden = true;
    submit.disabled = false;
    ready.textContent = "You can send your report now.";
    if (noticeHadFocus) submit.focus();
    return;
  }
  seconds.textContent = String(remaining);
  unit.textContent = remaining === 1 ? "second" : "seconds";
  setTimeout(updateRetryTime, 250);
}

updateRetryTime();
