const search = document.querySelector(".company-search");
const field = search.elements.q;
const popup = search.querySelector(".company-suggestions");
const list = popup.querySelector('[role="listbox"]');
const status = popup.querySelector('[role="status"]');
const loading = document.querySelector(".report-loading");
const loadingLabel = loading.querySelector('[role="status"]');

let timer;
let request;
let candidates = [];
let selected = -1;
let composing = false;
let imeKeyDown = false;
let pendingQuery = "";
let displayedQuery = "";

field.setAttribute("role", "combobox");
field.setAttribute("aria-autocomplete", "list");
field.setAttribute("aria-controls", list.id);
field.setAttribute("aria-expanded", "false");

function showPopup(visible) {
    popup.hidden = !visible;
    field.setAttribute("aria-expanded", String(visible));
}

function closePopup() {
    clearTimeout(timer);
    request?.abort();
    pendingQuery = "";
    displayedQuery = "";
    candidates = [];
    selected = -1;
    list.replaceChildren();
    status.textContent = "";
    field.removeAttribute("aria-activedescendant");
    showPopup(false);
}

function openCompany(company) {
    showLoading("기업 보고서를 불러오는 중입니다.");
    window.location.assign("/report?" + new URLSearchParams({code: company.code}));
}

function showLoading(message) {
    closePopup();
    loadingLabel.textContent = message;
    if (!loading.open) loading.showModal();
}

function highlight(index) {
    if (selected >= 0) list.children[selected].setAttribute("aria-selected", "false");
    selected = index;
    const option = list.children[index];
    option.setAttribute("aria-selected", "true");
    field.setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({block: "nearest"});
}

async function loadCandidates(query) {
    const controller = new AbortController();
    request = controller;
    try {
        const response = await fetch("/suggest?" + new URLSearchParams({q: query}), {
            signal: controller.signal,
            cache: "no-store",
        });
        const data = await response.json();
        if (controller.signal.aborted) return;
        if (!response.ok) {
            displayedQuery = "";
            candidates = [];
            list.replaceChildren();
            status.textContent = data.message;
            showPopup(true);
            return;
        }
        candidates = data.companies;
        status.textContent = candidates.length ? `기업 후보 ${candidates.length}개` : "일치하는 기업이 없습니다.";
        const options = candidates.map((company, index) => {
            const option = document.createElement("li");
            option.id = `company-option-${index}`;
            option.setAttribute("role", "option");
            option.setAttribute("aria-selected", "false");
            const name = document.createElement("strong");
            name.textContent = company.name;
            const identifier = document.createElement("span");
            identifier.textContent = company.stock
                ? `${company.stock} · 고유번호 ${company.code}`
                : `비상장 · 고유번호 ${company.code}`;
            option.append(name, identifier);
            option.addEventListener("click", () => {
                if (field.value.trim() === query) openCompany(company);
            });
            return option;
        });
        displayedQuery = query;
        list.replaceChildren(...options);
        showPopup(true);
    } catch (error) {
        if (!controller.signal.aborted) {
            displayedQuery = "";
            candidates = [];
            list.replaceChildren();
            status.textContent = "기업 후보를 불러올 수 없습니다. 다시 검색해 주세요.";
            showPopup(true);
        }
    }
}

function queueSearch() {
    const query = field.value.trim();
    if (!query) {
        closePopup();
        return;
    }
    if (query === pendingQuery) return;
    clearTimeout(timer);
    request?.abort();
    if (selected >= 0) list.children[selected].setAttribute("aria-selected", "false");
    selected = -1;
    field.removeAttribute("aria-activedescendant");
    pendingQuery = query;
    timer = setTimeout(() => loadCandidates(query), 55);
}

field.addEventListener("compositionstart", () => {
    composing = true;
});
field.addEventListener("compositionend", () => {
    composing = false;
    queueSearch();
});
field.addEventListener("input", queueSearch);
field.addEventListener("keyup", () => {
    imeKeyDown = false;
});
field.addEventListener("blur", () => {
    imeKeyDown = false;
});
search.addEventListener("submit", () => {
    showLoading("기업을 검색하고 있습니다. 일치하는 기업이 하나면 보고서를 불러옵니다.");
});
field.addEventListener("keydown", event => {
    if (composing || event.isComposing || event.keyCode === 229) {
        imeKeyDown = true;
        return;
    }
    // Windows can forward Enter again after compositionend, before the IME key is released.
    if (event.key === "Enter" && imeKeyDown) {
        event.preventDefault();
        return;
    }
    if (event.key === "Escape" || event.key === "Tab") {
        if (event.key === "Escape" && !popup.hidden) event.preventDefault();
        closePopup();
    } else if (event.key === "Enter" && selected >= 0) {
        event.preventDefault();
        openCompany(candidates[selected]);
    } else if (displayedQuery === field.value.trim() && candidates.length &&
               (event.key === "ArrowDown" || event.key === "ArrowUp")) {
        event.preventDefault();
        const next = event.key === "ArrowDown"
            ? (selected + 1) % candidates.length
            : (selected <= 0 ? candidates.length - 1 : selected - 1);
        highlight(next);
    }
});
document.addEventListener("pointerdown", event => {
    if (!search.contains(event.target)) closePopup();
});
document.addEventListener("click", event => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest('a[href^="/report?"], a[href="/sample"]');
    if (link && (!link.target || link.target === "_self")) {
        showLoading("기업 보고서를 불러오는 중입니다.");
    }
});
loading.addEventListener("cancel", event => event.preventDefault());
window.addEventListener("pagehide", closePopup);
window.addEventListener("pageshow", () => {
    if (loading.open) loading.close();
});
