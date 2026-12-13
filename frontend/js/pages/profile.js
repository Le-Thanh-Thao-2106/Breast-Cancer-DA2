const passwordForm = document.getElementById("passwordForm");
const passwordMessage = document.getElementById("passwordMessage");
const currentPassword = document.getElementById("currentPassword");
const newPassword = document.getElementById("newPassword");
const confirmation = document.getElementById("confirmNewPassword");

function reveal(button, visible) {
    const field = document.getElementById(button.dataset.passwordToggle);
    field.type = visible ? "text" : "password";
    button.setAttribute("aria-pressed", String(visible));
    button.setAttribute("aria-label", (visible ? "Ẩn " : "Hiện ") + field.labels[0].textContent.toLowerCase());
}

const toggles = passwordForm.querySelectorAll("[data-password-toggle]");
for (const button of toggles) {
    button.addEventListener("click", () => reveal(button, button.getAttribute("aria-pressed") !== "true"));
}

bindAccountForm(passwordForm, passwordMessage, async () => {
    if (newPassword.value !== confirmation.value) {
        confirmation.focus();
        throw new Error("Mật khẩu nhập lại chưa khớp.");
    }
    if (currentPassword.value === newPassword.value) {
        newPassword.focus();
        throw new Error("Hãy chọn mật khẩu khác mật khẩu hiện tại.");
    }
    const session = activeSessionToken();
    const body = { current_password: currentPassword.value, password: newPassword.value };
    passwordForm.reset();
    toggles.forEach(button => reveal(button, false));
    try {
        await accountRequest("password", body);
    } catch (error) {
        if (error.status === 401) return returnToSignIn();
        if (!error.status) throw new Error("Mất kết nối. Vui lòng kiểm tra lại trước khi thử tiếp.");
        throw error;
    }
    if (activeSessionToken() !== session) return;
    clearBreastCareSession();
    sessionStorage.setItem(BREASTCARE_REAUTH_KEY, String(Date.now()));
    passwordForm.hidden = true;
    const message = document.getElementById("accountLoading");
    document.body.classList.remove("account-ready");
    message.hidden = false;
    message.textContent = "Đã đổi mật khẩu. Vui lòng đăng nhập lại bằng mật khẩu mới.";
    setTimeout(() => location.replace("/launch.html"), 1800);
});

document.addEventListener("bc:account-ready", ({ detail: user }) => {
    window.ltOwner=user.site_owner===true;
    const name = user.full_name || user.email || "Người dùng";
    document.getElementById("profileName").textContent = name;
    document.getElementById("profileEmail").textContent = user.email || "";

    try {
        const items = JSON.parse(localStorage.getItem(getUserHistoryKey()) || "[]");
        if (Array.isArray(items)) {
            document.getElementById("profileAnalysisCount").textContent =
                items.length + " lần đã lưu trên trình duyệt này";
        }
    } catch {
        // The history link remains available without local storage.
    }

    const key = "bc_avatar_" + user.sub;
    const avatar = document.getElementById("profileAvatar");
    const input = document.getElementById("avatarUpload");
    const message = document.getElementById("avatarMessage");
    const remove = document.getElementById("removeAvatar");

    function renderAvatar() {
        const data = localStorage.getItem(key);
        remove.disabled = !data;
        if (data) {
            const image = document.createElement("img");
            image.src = data;
            image.alt = "Ảnh đại diện";
            avatar.replaceChildren(image);
        } else {
            avatar.textContent = name[0].toUpperCase();
        }
    }

    input.addEventListener("change", () => {
        const file = input.files?.[0];
        if (!file) return;
        input.value = "";
        if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 1024 * 1024) {
            message.textContent = "Chỉ nhận JPG, PNG, WebP tối đa 1 MB.";
            return;
        }
        const reader = new FileReader();
        reader.onload = () => {
            try {
                localStorage.setItem(key, reader.result);
                renderAvatar();
                showBreastCareAccountAvatar(reader.result);
                message.textContent = "Đã lưu ảnh đại diện trên trình duyệt này.";
            } catch {
                message.textContent = "Không thể lưu ảnh đại diện trên trình duyệt này.";
            }
        };
        reader.onerror = () => {
            message.textContent = "Không đọc được ảnh đã chọn.";
        };
        reader.readAsDataURL(file);
    });

    remove.addEventListener("click", () => {
        try {
            localStorage.removeItem(key);
            renderAvatar();
            showBreastCareAccountAvatar(null);
            message.textContent = "Đã xóa ảnh đại diện.";
        } catch {
            message.textContent = "Không thể xóa ảnh đại diện.";
        }
    });

    try {
        renderAvatar();
    } catch {
        avatar.textContent = name[0].toUpperCase();
        remove.disabled = true;
    }
});
