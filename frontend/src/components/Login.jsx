import { useState } from "react";
import { apiFetch, extractApiError } from "../api";

function Login({ onLogin }) {
  const [isRegister, setIsRegister] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  function toggleMode() {
    setIsRegister((prev) => !prev);
    setError("");
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setSubmitting(true);

    const endpoint = isRegister ? "/register/" : "/login/";

    try {
      const response = await apiFetch(endpoint, {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });

      const data = await response.json().catch(() => null);

      if (response.ok && data?.token) {
        onLogin(data.token);
      } else {
        setError(
          extractApiError(
            data,
            isRegister ? "Registration failed" : "Invalid username or password"
          )
        );
      }
    } catch {
      setError("Something went wrong. Try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="max-w-sm mx-auto mt-20 px-6">
      <h2 className="text-2xl font-bold text-gray-800 mb-6 text-center">
        {isRegister ? "Create Account" : "Login"}
      </h2>
      <form onSubmit={handleSubmit} className="space-y-4">
        <input
          type="text"
          placeholder="Username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
          className="w-full border border-gray-300 rounded-xl px-4 py-2 focus:outline-none focus:ring-2 focus:ring-purple-400"
        />
        <input
          type="password"
          placeholder="Password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          className="w-full border border-gray-300 rounded-xl px-4 py-2 focus:outline-none focus:ring-2 focus:ring-purple-400"
        />
        {error && <p className="text-red-500 text-sm">{error}</p>}
        <button
          type="submit"
          disabled={submitting}
          className="w-full bg-purple-600 text-white py-2 rounded-xl font-semibold hover:bg-purple-700 transition-colors disabled:opacity-60"
        >
          {submitting
            ? isRegister
              ? "Registering..."
              : "Logging in..."
            : isRegister
            ? "Register"
            : "Log In"}
        </button>
      </form>
      <p className="text-center text-sm text-gray-500 mt-4">
        {isRegister ? "Already have an account?" : "Don't have an account?"}{" "}
        <button
          type="button"
          onClick={toggleMode}
          className="text-purple-600 font-semibold hover:underline"
        >
          {isRegister ? "Log In" : "Register"}
        </button>
      </p>
    </div>
  );
}

export default Login;
