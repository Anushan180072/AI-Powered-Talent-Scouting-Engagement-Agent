const sampleRequest = {
  job_description: `We are looking for a Senior Full Stack Engineer to join our product team in Bangalore.

Requirements:
- 5+ years of experience in full-stack development
- Strong proficiency in React, TypeScript, and Node.js
- Experience with PostgreSQL, AWS, and GraphQL
- Familiarity with Docker and CI/CD pipelines
- Good understanding of system design and scalable architecture

Nice to have:
- Experience with Redis or Kafka
- Background in fintech or e-commerce products

Role: You will own features end-to-end, from UI to database, and collaborate with PMs and designers.
Location: Bangalore (remote-friendly)
Salary: 25-35 LPA`,
  top_n_for_outreach: 5,
};

const state = {
  parsedJD: null,
  shortlist: [],
  matchedCount: 0,
  outreachCount: 0,
  running: false,
};

const form = document.getElementById("scout-form");
const apiKeyInput = document.getElementById("api-key");
const jdFileInput = document.getElementById("jd-file");
const resumeFilesInput = document.getElementById("resume-files");
const jdFileSummary = document.getElementById("jd-file-summary");
const resumeFilesSummary = document.getElementById("resume-files-summary");
const topNInput = document.getElementById("top-n");
const jobDescriptionInput = document.getElementById("job-description");
const sampleBtn = document.getElementById("sample-btn");
const resetBtn = document.getElementById("reset-btn");
const submitBtn = document.getElementById("submit-btn");
const uploadResumesBtn = document.getElementById("upload-resumes-btn");
const runBadge = document.getElementById("run-badge");
const candidatePoolBadge = document.getElementById("candidate-pool-badge");
const eventConsole = document.getElementById("event-console");
const formStatusNote = document.getElementById("form-status-note");
const heroStatus = document.getElementById("hero-status");
const heroPoolCount = document.getElementById("hero-pool-count");
const heroTopCandidate = document.getElementById("hero-top-candidate");
const heroTopScore = document.getElementById("hero-top-score");
const statMatched = document.getElementById("stat-matched");
const statOutreach = document.getElementById("stat-outreach");
const statShortlist = document.getElementById("stat-shortlist");
const parsedJDEmpty = document.getElementById("parsed-jd-empty");
const parsedJDPanel = document.getElementById("parsed-jd");
const resultsEmpty = document.getElementById("results-empty");
const resultsGrid = document.getElementById("results-grid");

const stageNodes = {
  parse: document.querySelector('[data-stage="parse"]'),
  match: document.querySelector('[data-stage="match"]'),
  outreach: document.querySelector('[data-stage="outreach"]'),
  rank: document.querySelector('[data-stage="rank"]'),
};

sampleBtn.addEventListener("click", () => {
  topNInput.value = String(sampleRequest.top_n_for_outreach);
  jobDescriptionInput.value = sampleRequest.job_description;
  formStatusNote.textContent = "Sample JD loaded. You can run immediately or attach candidate resumes first.";
});

jdFileInput.addEventListener("change", () => {
  const file = jdFileInput.files[0];
  jdFileSummary.textContent = file
    ? `Selected JD PDF: ${file.name}`
    : "No JD PDF selected.";
  updateFormStatusNote();
});

resumeFilesInput.addEventListener("change", () => {
  const files = Array.from(resumeFilesInput.files || []);
  resumeFilesSummary.textContent = files.length
    ? `${files.length} resume file(s) selected: ${files.slice(0, 3).map((file) => file.name).join(", ")}${files.length > 3 ? "..." : ""}`
    : "No resumes selected yet.";
  updateFormStatusNote();
});

uploadResumesBtn.addEventListener("click", async () => {
  const geminiApiKey = apiKeyInput.value.trim();
  const resumeFiles = Array.from(resumeFilesInput.files || []);

  if (!geminiApiKey) {
    appendEvent("error", "Gemini API key is required to parse candidate resumes.");
    return;
  }

  if (!resumeFiles.length) {
    appendEvent("error", "Select at least one resume file before importing.");
    return;
  }

  await importCandidateResumes(geminiApiKey, resumeFiles);
});

resetBtn.addEventListener("click", resetWorkspace);

form.addEventListener("submit", async (event) => {
  event.preventDefault();

  const payload = {
    gemini_api_key: apiKeyInput.value.trim(),
    top_n_for_outreach: Number(topNInput.value),
    job_description: jobDescriptionInput.value.trim(),
  };
  const jdFile = jdFileInput.files[0];
  const resumeFiles = Array.from(resumeFilesInput.files || []);

  if (!payload.gemini_api_key || (!payload.job_description && !jdFile)) {
    appendEvent("error", "Gemini API key and either a JD PDF or job description text are required.");
    setRunState("error", "Missing required inputs");
    return;
  }

  if (resumeFiles.length) {
    const imported = await importCandidateResumes(payload.gemini_api_key, resumeFiles, { auto: true });
    if (!imported) {
      setRunState("error", "Resume import failed");
      return;
    }
  }

  await runScout(payload, jdFile);
});

function resetWorkspace() {
  state.parsedJD = null;
  state.shortlist = [];
  state.matchedCount = 0;
  state.outreachCount = 0;
  state.running = false;

  eventConsole.innerHTML = "";
  statMatched.textContent = "0";
  statOutreach.textContent = "0";
  statShortlist.textContent = "0";
  heroStatus.textContent = "Ready";
  heroPoolCount.textContent = "-";
  heroTopCandidate.textContent = "-";
  heroTopScore.textContent = "No shortlist yet";
  jdFileInput.value = "";
  resumeFilesInput.value = "";
  jdFileSummary.textContent = "No JD PDF selected.";
  resumeFilesSummary.textContent = "No resumes selected yet.";
  formStatusNote.textContent = "Add a JD and optional resumes, then launch the pipeline.";

  parsedJDEmpty.classList.remove("hidden");
  parsedJDPanel.classList.add("hidden");
  resultsEmpty.classList.remove("hidden");
  resultsGrid.classList.add("hidden");
  resultsGrid.innerHTML = "";

  Object.values(stageNodes).forEach((node) => {
    node.classList.remove("active", "complete");
  });

  setRunState("idle", "Workspace reset");
}

async function importCandidateResumes(geminiApiKey, resumeFiles, options = {}) {
  const auto = Boolean(options.auto);
  setControlsDisabled(true);
  appendEvent(
    "info",
    auto
      ? `Auto-importing ${resumeFiles.length} resume file(s) into the candidate pool before matching...`
      : `Importing ${resumeFiles.length} resume file(s) into the live candidate pool...`,
  );

  try {
    const formData = new FormData();
    formData.append("gemini_api_key", geminiApiKey);
    resumeFiles.forEach((file) => formData.append("resume_files", file));

    const response = await fetch("/candidates/upload", {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      const details = await safeReadError(response);
      throw new Error(details || `Resume upload failed with status ${response.status}`);
    }

    const payload = await response.json();
    appendEvent(
      "resume_import",
      `Imported ${payload.imported} candidate(s) from ${payload.uploaded} file(s). Pool: ${payload.candidate_pool_before} -> ${payload.candidate_pool_after}.`,
    );
    (payload.results || []).forEach((result) => {
      appendEvent("resume_saved", `${result.file_name} -> ${result.candidate_name} (${result.action})`);
    });
    (payload.failed || []).forEach((failure) => {
      appendEvent("resume_error", `${failure.file_name}: ${failure.error}`);
    });
    await refreshCandidatePoolBadge();
    if (payload.imported > 0) {
      resumeFilesInput.value = "";
      resumeFilesSummary.textContent = "No resumes selected yet.";
    }
    updateFormStatusNote();
    return payload.imported > 0;
  } catch (error) {
    appendEvent("error", error.message || "Resume import failed.");
    return false;
  } finally {
    setControlsDisabled(false);
  }
}

async function runScout(payload, jdFile) {
  resetWorkspace();
  state.running = true;
  setRunState("running", "Streaming pipeline");
  setControlsDisabled(true);
  setActiveStage("parse");
  appendEvent("info", jdFile ? `Starting talent scout pipeline from PDF: ${jdFile.name}` : "Starting talent scout pipeline...");
  formStatusNote.textContent = "Pipeline is running. You can follow the stage progress in the telemetry panel.";

  try {
    const response = jdFile
      ? await fetchPDFScout(payload, jdFile)
      : await fetch("/scout/stream", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify(payload),
        });

    if (!response.ok || !response.body) {
      const details = await safeReadError(response);
      throw new Error(details || `Request failed with status ${response.status}`);
    }

    await consumeSSE(response.body);
  } catch (error) {
    appendEvent("error", error.message || "Request failed.");
    setRunState("error", "Pipeline failed");
    heroStatus.textContent = "Needs attention";
  } finally {
    state.running = false;
    setControlsDisabled(false);
    updateFormStatusNote();
  }
}

async function fetchPDFScout(payload, jdFile) {
  const formData = new FormData();
  formData.append("gemini_api_key", payload.gemini_api_key);
  formData.append("top_n_for_outreach", String(payload.top_n_for_outreach));
  formData.append("jd_file", jdFile);

  return fetch("/scout/pdf/stream", {
    method: "POST",
    body: formData,
  });
}

async function consumeSSE(stream) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });
    const messages = buffer.split("\n\n");
    buffer = messages.pop() || "";

    for (const message of messages) {
      const dataLine = message
        .split("\n")
        .find((line) => line.startsWith("data: "));

      if (!dataLine) {
        continue;
      }

      const parsed = JSON.parse(dataLine.slice(6));
      handleEvent(parsed.event, parsed.payload || {});
    }
  }
}

function handleEvent(eventName, payload) {
  switch (eventName) {
    case "jd_parsed":
      state.parsedJD = payload;
      renderParsedJD(payload);
      setStageComplete("parse");
      setActiveStage("match");
      appendEvent("jd_parsed", `Parsed ${payload.role_title || "role"} with ${(payload.required_skills || []).length} required skills.`);
      heroStatus.textContent = payload.role_title || "JD parsed";
      break;
    case "candidate_matched":
      state.matchedCount += 1;
      statMatched.textContent = String(state.matchedCount);
      appendEvent("candidate_matched", `${payload.name} scored ${formatScore(payload.match_score)} match.`);
      if (state.matchedCount === 1) {
        setActiveStage("match");
      }
      break;
    case "outreach_complete":
      if (!stageNodes.match.classList.contains("complete")) {
        setStageComplete("match");
      }
      setActiveStage("outreach");
      state.outreachCount += 1;
      statOutreach.textContent = String(state.outreachCount);
      appendEvent("outreach_complete", `${payload.name} responded with ${payload.tone} tone and ${formatScore(payload.interest_score)} interest.`);
      break;
    case "shortlist_ready":
      setStageComplete("outreach");
      setActiveStage("rank");
      state.shortlist = payload.shortlist || [];
      statShortlist.textContent = String(state.shortlist.length);
      renderResults(state.shortlist);
      setStageComplete("rank");
      setRunState("success", "Shortlist ready");
      heroStatus.textContent = "Shortlist complete";
      if (state.shortlist[0]) {
        heroTopCandidate.textContent = state.shortlist[0].name;
        heroTopScore.textContent = `${formatScore(state.shortlist[0].combined_rank_score)} combined rank score`;
      }
      appendEvent("shortlist_ready", `Final shortlist created with ${state.shortlist.length} ranked candidates.`);
      break;
    case "error":
      appendEvent("error", payload.message || "Pipeline error");
      setRunState("error", "Pipeline failed");
      heroStatus.textContent = "Needs attention";
      break;
    default:
      appendEvent("info", `${eventName} event received`);
  }
}

function setControlsDisabled(disabled) {
  submitBtn.disabled = disabled;
  sampleBtn.disabled = disabled;
  resetBtn.disabled = disabled;
  uploadResumesBtn.disabled = disabled;
  topNInput.disabled = disabled;
  jdFileInput.disabled = disabled;
  resumeFilesInput.disabled = disabled;
  apiKeyInput.disabled = disabled;
  jobDescriptionInput.disabled = disabled;
}

function setRunState(kind, label) {
  runBadge.className = `status-badge ${kind}`;
  runBadge.textContent = label;
}

function setActiveStage(stage) {
  Object.entries(stageNodes).forEach(([name, node]) => {
    if (name === stage) {
      node.classList.add("active");
    } else {
      node.classList.remove("active");
    }
  });
}

function setStageComplete(stage) {
  const node = stageNodes[stage];
  if (!node) {
    return;
  }
  node.classList.remove("active");
  node.classList.add("complete");
}

function appendEvent(type, message) {
  const line = document.createElement("div");
  line.className = "event-line";
  line.innerHTML = `<strong>[${new Date().toLocaleTimeString()}] ${type}</strong><br>${escapeHtml(message)}`;
  eventConsole.prepend(line);
}

function renderParsedJD(jd) {
  parsedJDEmpty.classList.add("hidden");
  parsedJDPanel.classList.remove("hidden");

  document.getElementById("jd-role-title").textContent = jd.role_title || "-";
  document.getElementById("jd-role-type").textContent = jd.role_type || "-";
  document.getElementById("jd-experience").textContent = `${jd.min_experience_years ?? "-"} - ${jd.max_experience_years ?? "-"} yrs`;
  document.getElementById("jd-location").textContent = jd.remote_ok ? `${jd.location || "Flexible"} · Remote OK` : (jd.location || "-");
  renderTags(document.getElementById("jd-required-skills"), jd.required_skills || [], "tag");
  renderTags(document.getElementById("jd-nice-skills"), jd.nice_to_have_skills || [], "tag muted");
  renderList(document.getElementById("jd-responsibilities"), jd.key_responsibilities || []);
  document.getElementById("jd-company-context").textContent = jd.company_context || "No additional company context extracted.";
}

function renderResults(shortlist) {
  resultsEmpty.classList.add("hidden");
  resultsGrid.classList.remove("hidden");
  resultsGrid.innerHTML = "";

  shortlist.forEach((candidate) => {
    const card = document.createElement("article");
    card.className = "candidate-card";
    card.innerHTML = `
      <div class="candidate-top">
        <div>
          <h3>${escapeHtml(candidate.name)}</h3>
          <div class="candidate-meta">
            ${escapeHtml(candidate.current_title)} at ${escapeHtml(candidate.current_company)} ·
            ${escapeHtml(candidate.location)} · ${candidate.years_of_experience} yrs
          </div>
        </div>
        <div class="rank-pill">#${candidate.rank}</div>
      </div>

      <div class="score-row">
        <div class="score-card">
          <span class="stat-label">Combined</span>
          <strong>${formatScore(candidate.combined_rank_score)}</strong>
        </div>
        <div class="score-card">
          <span class="stat-label">Match</span>
          <strong>${formatScore(candidate.match_score)}</strong>
        </div>
        <div class="score-card">
          <span class="stat-label">Interest</span>
          <strong>${formatScore(candidate.interest_score)}</strong>
        </div>
      </div>

      <div class="candidate-summary">${escapeHtml(candidate.recruiter_summary || "")}</div>

      <div class="candidate-section-title">Matched skills</div>
      <div class="chip-row" id="matched-${candidate.candidate_id}"></div>

      <div class="candidate-section-title">Missing skills</div>
      <div class="chip-row" id="missing-${candidate.candidate_id}"></div>

      <div class="breakdown-grid">
        <div class="mini-score">
          <label>Skills score</label>
          <strong>${formatScore(candidate.match_breakdown.skills_score)}</strong>
        </div>
        <div class="mini-score">
          <label>Experience score</label>
          <strong>${formatScore(candidate.match_breakdown.experience_score)}</strong>
        </div>
        <div class="mini-score">
          <label>Role alignment</label>
          <strong>${formatScore(candidate.match_breakdown.role_alignment_score)}</strong>
        </div>
        <div class="mini-score">
          <label>Location score</label>
          <strong>${formatScore(candidate.match_breakdown.location_score)}</strong>
        </div>
      </div>

      <div class="breakdown-grid">
        <div class="mini-score">
          <label>Tone</label>
          <strong>${escapeHtml(candidate.outreach.response_tone)}</strong>
        </div>
        <div class="mini-score">
          <label>Availability</label>
          <strong>${escapeHtml(candidate.outreach.availability)}</strong>
        </div>
        <div class="mini-score">
          <label>Notice weeks</label>
          <strong>${candidate.notice_weeks}</strong>
        </div>
        <div class="mini-score">
          <label>Expected CTC</label>
          <strong>${candidate.expected_ctc_lpa} LPA</strong>
        </div>
      </div>

      <div class="reply-box">
        <div class="candidate-section-title">Candidate reply</div>
        <div class="reply-copy">${escapeHtml(candidate.outreach.candidate_reply || "")}</div>
      </div>
    `;

    resultsGrid.appendChild(card);
    renderTags(
      card.querySelector(`#matched-${candidate.candidate_id}`),
      candidate.match_breakdown.matched_required_skills || [],
      "tag good",
    );
    renderTags(
      card.querySelector(`#missing-${candidate.candidate_id}`),
      candidate.match_breakdown.missing_required_skills || ["No critical gaps"],
      candidate.match_breakdown.missing_required_skills?.length ? "tag missing" : "tag",
    );
  });
}

function renderTags(container, items, className) {
  container.innerHTML = "";
  items.forEach((item) => {
    const tag = document.createElement("span");
    tag.className = className;
    tag.textContent = item;
    container.appendChild(tag);
  });
}

function renderList(container, items) {
  container.innerHTML = "";
  if (!items.length) {
    const li = document.createElement("li");
    li.textContent = "No responsibilities extracted.";
    container.appendChild(li);
    return;
  }

  items.forEach((item) => {
    const li = document.createElement("li");
    li.textContent = item;
    container.appendChild(li);
  });
}

async function safeReadError(response) {
  try {
    const data = await response.json();
    return data.detail || JSON.stringify(data);
  } catch {
    return await response.text();
  }
}

async function refreshCandidatePoolBadge() {
  try {
    const response = await fetch("/health");
    if (!response.ok) {
      return;
    }
    const data = await response.json();
    candidatePoolBadge.className = "status-badge success";
    candidatePoolBadge.textContent = `${data.candidate_pool_size} candidates`;
    heroPoolCount.textContent = data.candidate_pool_size;
  } catch {
    candidatePoolBadge.className = "status-badge idle";
    candidatePoolBadge.textContent = "Pool unavailable";
    heroPoolCount.textContent = "-";
  }
}

function updateFormStatusNote() {
  if (state.running) {
    formStatusNote.textContent = "Pipeline is running. You can follow the stage progress in the telemetry panel.";
    return;
  }

  const hasResumeFiles = Array.from(resumeFilesInput.files || []).length > 0;
  const hasJDPdf = Boolean(jdFileInput.files[0]);
  const hasJDText = Boolean(jobDescriptionInput.value.trim());

  if (hasResumeFiles && (hasJDPdf || hasJDText)) {
    formStatusNote.textContent = "Your selected resumes will be imported before the JD matching run starts.";
  } else if (hasResumeFiles) {
    formStatusNote.textContent = "Resumes are ready for import. Add a JD next, or import them separately.";
  } else if (hasJDPdf || hasJDText) {
    formStatusNote.textContent = "JD input is ready. You can run now or attach candidate resumes first.";
  } else {
    formStatusNote.textContent = "Add a JD and optional resumes, then launch the pipeline.";
  }
}

function formatScore(value) {
  const num = Number(value);
  return Number.isFinite(num) ? num.toFixed(1) : "-";
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

resetWorkspace();
refreshCandidatePoolBadge();
updateFormStatusNote();
