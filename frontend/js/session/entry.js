const identityEntry = document.documentElement.dataset.identityEntry;
const home = location.pathname === "/" || location.pathname === "/index.html";
const launchCompleted = sessionStorage.getItem("bc_launch_completed") === "1";
sessionStorage.removeItem("bc_launch_completed");
const reloading = performance.getEntriesByType("navigation")[0]?.type === "reload";
const fromBreastCare = document.referrer && new URL(document.referrer).origin === location.origin;

if (identityEntry || location.pathname === "/" || (home && !launchCompleted && !reloading && !fromBreastCare)) {
    sessionStorage.removeItem("bc_session_token");
    sessionStorage.removeItem("bc_verified_profile");
    sessionStorage.removeItem("bc_user");
    sessionStorage.removeItem("bc_sign_in_attempt");
    sessionStorage.removeItem("bc_launch_attempt");
    location.replace(identityEntry
        ? "https://thanhthao-identity-sso.onrender.com/" + identityEntry + ".html"
        : "/login.html");
}
