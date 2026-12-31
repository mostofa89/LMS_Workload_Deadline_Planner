// Run setupDeadlineX once in the editor. Copy the secret from Script Properties to Render.
function setupDeadlineX() {
  const props = PropertiesService.getScriptProperties();
  if (!props.getProperty("APPS_SCRIPT_SECRET")) {
    props.setProperty("APPS_SCRIPT_SECRET", (Utilities.getUuid() + Utilities.getUuid()).replace(/-/g, ""));
  }
  console.log("Setup complete. Remaining recipients: " + MailApp.getRemainingDailyQuota());
}

function reply_(ok) {
  return ContentService.createTextOutput(JSON.stringify({ok: ok}))
    .setMimeType(ContentService.MimeType.JSON);
}

function doPost(e) {
  try {
    const key = PropertiesService.getScriptProperties().getProperty("APPS_SCRIPT_SECRET");
    if (!key || key.length < 32 || e.postData.contents.length > 300000) return reply_(false);
    const {payload, signature} = JSON.parse(e.postData.contents);
    if (typeof payload !== "string" || typeof signature !== "string" || !/^[a-f0-9]{64}$/.test(signature))
      return reply_(false);
    const bytes = Utilities.computeHmacSha256Signature(payload, key, Utilities.Charset.UTF_8);
    const expected = bytes.map(b => ("0" + (b & 255).toString(16)).slice(-2)).join("");
    let diff = 0;
    for (let i = 0; i < 64; i++) diff |= signature.charCodeAt(i) ^ expected.charCodeAt(i);
    if (diff) return reply_(false);
    const msg = JSON.parse(payload);
    if (!Number.isInteger(msg.ts) || Math.abs(Date.now()/1000 - msg.ts) > 120 ||
        !/^[a-f0-9]{32}$/.test(msg.id) || !/^[^\s,;@]+@[^\s,;@]+$/.test(msg.to) ||
        /[\r\n]/.test(msg.subject)) return reply_(false);
    const lock = LockService.getScriptLock();
    if (!lock.tryLock(2000)) return reply_(false);
    try {
      const cache = CacheService.getScriptCache();
      if (cache.get(msg.id) || MailApp.getRemainingDailyQuota() < 1) return reply_(false);
      cache.put(msg.id, "sent", 300);
    } finally {
      lock.releaseLock();
    }
    MailApp.sendEmail({to:msg.to, subject:msg.subject, body:msg.body, htmlBody:msg.html, name:"DeadlineX"});
    return reply_(true);
  } catch (_) {
    return reply_(false);
  }
}
