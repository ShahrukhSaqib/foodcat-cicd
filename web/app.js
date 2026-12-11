"use strict";

function versionText(version) {
  if (version.build === "local") return "Version " + version.version + " (local copy)";
  return "Version " + version.version + ", build " + version.build +
    (version.commit ? " (commit " + version.commit + ")" : "");
}

async function loadVersion() {
  try {
    const reply = await fetch("/api/version");
    if (!reply.ok) return;
    const version = await reply.json();
    const footerVersion = document.getElementById("version");
    footerVersion.append(document.createTextNode(versionText(version)));
    footerVersion.hidden = false;
  } catch {
    // The page is still usable if build information is unavailable.
  }
}

loadVersion();
