// ==========================================
// ELEMENTS
// ==========================================

const chatArea = document.getElementById("chat-area");

const messagesContainer =
    document.getElementById("messages-container");

const welcomeScreen =
    document.getElementById("welcome-screen");

const userInput =
    document.getElementById("user-input");

const sendBtn =
    document.getElementById("send-btn");

const newChatBtn =
    document.getElementById("new-chat");

const sidebar =
    document.getElementById("sidebar");

const menuBtn =
    document.getElementById("menu-btn");

const closeSidebar =
    document.getElementById("close-sidebar");


// ==========================================
// CHAT HISTORY
// ==========================================

let history = [];

let isLoading = false;


// ==========================================
// AUTO RESIZE TEXTAREA
// ==========================================

userInput.addEventListener("input", () => {

    userInput.style.height = "auto";

    userInput.style.height =
        Math.min(userInput.scrollHeight, 180) + "px";

});


// ==========================================
// CREATE MESSAGE
// ==========================================

function addMessage(message, type) {

    const row = document.createElement("div");

    row.className =
        type === "user" ? "message-row user-row" : "message-row bot-row";

    const div = document.createElement("div");

    div.className =
        type === "user" ? "message user-message" : "message bot-message";

    div.textContent = message;

    row.appendChild(div);

    messagesContainer.appendChild(row);

    scrollToBottom();

    return row;

}


// ==========================================
// LOADING ANIMATION
// ==========================================

function showLoading() {

    const row = document.createElement("div");

    row.className = "message-row bot-row";

    row.innerHTML = `
        <div class="loading">
            <span></span>
            <span></span>
            <span></span>
        </div>
    `;

    messagesContainer.appendChild(row);

    scrollToBottom();

    return row;

}


// ==========================================
// SEARCH STATUS
// ==========================================

function addSearchStatus(row, searchUsed) {

    const status = document.createElement("div");

    status.className = "search-status";

    if (searchUsed) {

        status.textContent = "🌐 Web search used";

    } else {

        status.textContent = "✦ Answered using AI knowledge";

    }

    row.insertBefore(status, row.firstChild);

}


// ==========================================
// DISPLAY SOURCES
// ==========================================

function displaySources(row, sources) {

    if (!sources || sources.length === 0) return;

    const container = document.createElement("div");

    container.className = "sources-container";

    const title = document.createElement("div");

    title.className = "sources-title";

    title.textContent = "🌐 Web Sources";

    container.appendChild(title);

    sources.forEach(source => {

        const link = document.createElement("a");

        try {

            const url = new URL(source.link);

            if (!["https:", "http:"].includes(url.protocol)) return;

            link.href = url.href;

        } catch {

            return;

        }

        link.className = "source-link";

        link.textContent = source.title || source.link;

        link.target = "_blank";

        link.rel = "noopener noreferrer";

        container.appendChild(link);

    });

    row.appendChild(container);

}


// ==========================================
// SCROLL TO BOTTOM
// ==========================================

function scrollToBottom() {

    chatArea.scrollTop = chatArea.scrollHeight;

}


// ==========================================
// SEND MESSAGE
// ==========================================

async function sendMessage() {

    const message = userInput.value.trim();

    if (!message || isLoading) return;

    isLoading = true;

    sendBtn.disabled = true;

    welcomeScreen.style.display = "none";

    // Display user message
    addMessage(message, "user");

    userInput.value = "";

    userInput.style.height = "auto";

    // Show loading animation
    const loading = showLoading();

    try {

        const response = await fetch("/api/chat", {

            method: "POST",

            headers: {

                "Content-Type": "application/json"

            },

            body: JSON.stringify({

                message: message,

                history: history

            })

        });


        const data = await response.json();

        loading.remove();

        if (!response.ok) {

            throw new Error(data.error || "Request failed");

        }


        // Create AI message
        const botRow = addMessage(data.response, "bot");


        // Show automatic search status
        addSearchStatus(botRow, data.search_used);


        // Show sources
        displaySources(botRow, data.sources);


        // Update history
        history.push({

            role: "user",

            content: message

        });

        history.push({

            role: "assistant",

            content: data.response

        });


        scrollToBottom();

    }

    catch (error) {

        loading.remove();

        addMessage(
            "Something went wrong: " + error.message,
            "bot"
        );

        console.error(error);

    }

    finally {

        isLoading = false;

        sendBtn.disabled = false;

        userInput.focus();

    }

}


// ==========================================
// SEND BUTTON
// ==========================================

sendBtn.addEventListener("click", sendMessage);


// ==========================================
// ENTER KEY
// ==========================================

userInput.addEventListener("keydown", event => {

    if (event.key === "Enter" && !event.shiftKey) {

        event.preventDefault();

        sendMessage();

    }

});


// ==========================================
// NEW CHAT
// ==========================================

newChatBtn.addEventListener("click", () => {

    if (isLoading) return;

    history = [];

    messagesContainer.innerHTML = "";

    welcomeScreen.style.display = "block";

    userInput.value = "";

    userInput.focus();

    sidebar.classList.remove("open");

});


// ==========================================
// SUGGESTION CARDS
// ==========================================

document.querySelectorAll(".suggestion-card").forEach(card => {

    card.addEventListener("click", () => {

        userInput.value = card.dataset.prompt;

        sendMessage();

    });

});


// ==========================================
// MOBILE SIDEBAR
// ==========================================

menuBtn.addEventListener("click", () => {

    sidebar.classList.add("open");

});

closeSidebar.addEventListener("click", () => {

    sidebar.classList.remove("open");

});