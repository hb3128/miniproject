const search = document.querySelector(".company-search");
const field = search.elements.q;
const popup = search.querySelector(".company-suggestions");
const list = popup.querySelector('[role="listbox"]');
const status = popup.querySelector('[role="status"]');

let timer;
let request;
let candidates = [];
let selected = -1;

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
    candidates = [];
    selected = -1;
    list.replaceChildren();
    status.textContent = "";
    field.removeAttribute("aria-activedescendant");
    showPopup(false);
}

function openCompany(company) {
    window.location.assign("/report?" + new URLSearchParams({code: company.code}));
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
    status.textContent = "기업 후보를 찾는 중…";
    showPopup(true);
    try {
        const response = await fetch("/suggest?" + new URLSearchParams({q: query}), {
            signal: controller.signal,
            cache: "no-store",
        });
        const data = await response.json();
        if (controller.signal.aborted) return;
        if (!response.ok) {
            status.textContent = data.message;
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
            option.addEventListener("click", () => openCompany(company));
            return option;
        });
        list.replaceChildren(...options);
    } catch (error) {
        if (!controller.signal.aborted) status.textContent = "기업 후보를 불러올 수 없습니다. 다시 검색해 주세요.";
    }
}

function queueSearch() {
    closePopup();
    const query = field.value.trim();
    if (query) timer = setTimeout(() => loadCandidates(query), 220);
}

field.addEventListener("compositionstart", closePopup);
field.addEventListener("compositionend", queueSearch);
field.addEventListener("input", event => {
    if (!event.isComposing) queueSearch();
});
field.addEventListener("focus", queueSearch);
field.addEventListener("keydown", event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape" || event.key === "Tab") {
        if (event.key === "Escape" && !popup.hidden) event.preventDefault();
        closePopup();
    } else if (event.key === "Enter" && selected >= 0) {
        event.preventDefault();
        openCompany(candidates[selected]);
    } else if (candidates.length && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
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
window.addEventListener("pagehide", closePopup);
