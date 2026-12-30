import { zodResolver } from "@hookform/resolvers/zod";
import { Eye, EyeOff, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation } from "react-router-dom";
import { z } from "zod";
import { ErrorBanner } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";

const loginSchema = z.object({
  email: z.string().email("Enter a valid business email address."),
  password: z.string().min(1, "Password is required."),
});

const registerSchema = z.object({
  full_name: z.string().min(2, "Full name must be at least 2 characters."),
  organization_name: z.string().min(2, "Business name must be at least 2 characters."),
  email: z.string().email("Enter a valid business email address."),
  password: z.string().min(8, "Password must be at least 8 characters."),
  gstin: z
    .string()
    .trim()
    .optional()
    .refine(
      (val) => !val || /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$/i.test(val),
      "Enter a valid 15-character GSTIN or leave blank.",
    ),
});

type LoginFormValues = z.infer<typeof loginSchema>;
type RegisterFormValues = z.infer<typeof registerSchema>;

export function AuthPage() {
  const { login, register: registerOrg } = useAuth();
  const location = useLocation();
  const [mode, setMode] = useState<"login" | "register">(() =>
    location.pathname === "/register" ? "register" : "login",
  );
  const [showPassword, setShowPassword] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    setMode(location.pathname === "/register" ? "register" : "login");
    setFormError(null);
  }, [location.pathname]);

  const loginForm = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  const registerForm = useForm<RegisterFormValues>({
    resolver: zodResolver(registerSchema),
    defaultValues: {
      full_name: "",
      organization_name: "",
      email: "",
      password: "",
      gstin: "",
    },
  });

  async function onLoginSubmit(values: LoginFormValues) {
    setFormError(null);
    try {
      await login(values.email, values.password);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Unable to sign in.");
    }
  }

  async function onRegisterSubmit(values: RegisterFormValues) {
    setFormError(null);
    try {
      await registerOrg({
        full_name: values.full_name,
        organization_name: values.organization_name,
        email: values.email,
        password: values.password,
        gstin: values.gstin?.trim() ? values.gstin.trim().toUpperCase() : undefined,
      });
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Unable to create workspace.");
    }
  }

  return (
    <div className="grid min-h-screen grid-cols-1 bg-[#F8FAFC] lg:grid-cols-2">
      {/* Left Brand Panel (Dark Navy #0F172A, Float/Tesorio-inspired restrained authority) */}
      <aside className="hidden flex-col justify-between bg-[#0F172A] p-12 text-white lg:flex">
        <Link to="/" className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-md bg-[#2563EB]">
            <ShieldCheck className="h-5 w-5 text-white" aria-hidden="true" />
          </div>
          <span className="font-heading text-xl font-extrabold tracking-tight">CollectIQ</span>
        </Link>

        <div className="max-w-md">
          <h1 className="font-heading text-3xl font-extrabold leading-tight tracking-tight text-white">
            Don&apos;t Chase Payments. Predict Them.
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-[#CBD5E1]">
            Predictive receivables intelligence built for Indian manufacturers, wholesalers, and B2B
            suppliers. Track GST-aware invoices, reconcile partial payments, and import Tally or
            Zoho exports in minutes.
          </p>

          <dl className="mt-10 grid grid-cols-2 gap-6 border-t border-[#1E293B] pt-8 text-xs">
            <div>
              <dt className="font-medium text-[#94A3B8]">Import Ready</dt>
              <dd className="mt-1 text-sm font-semibold text-white">Tally, Zoho &amp; Excel</dd>
            </div>
            <div>
              <dt className="font-medium text-[#94A3B8]">Built for India</dt>
              <dd className="mt-1 text-sm font-semibold text-white">INR &amp; GST Ready</dd>
            </div>
          </dl>
        </div>

        <p className="text-xs text-[#64748B]">
          Private business workspace · Role-based team access
        </p>
      </aside>

      {/* Right Form Panel (Clean white Float-inspired auth card) */}
      <main className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-md">
          <div className="mb-8 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-[#2563EB] text-white">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </div>
            <span className="font-heading text-lg font-extrabold text-[#0F172A]">CollectIQ</span>
          </div>

          <div className="rounded-lg border border-[#E2E8F0] bg-white p-8">
            <div className="mb-6">
              <h2 className="font-heading text-xl font-bold text-[#0F172A]">
                {mode === "login" ? "Sign in to your workspace" : "Create your business workspace"}
              </h2>
              <p className="mt-1 text-xs text-[#64748B]">
                {mode === "login"
                  ? "Track outstanding payments, customer replies, and cash flow."
                  : "Set up a private workspace for your business finance team."}
              </p>
            </div>

            {formError && (
              <div className="mb-5">
                <ErrorBanner message={formError} />
              </div>
            )}

            {mode === "login" ? (
              <form
                onSubmit={loginForm.handleSubmit(onLoginSubmit)}
                className="space-y-4"
                noValidate
              >
                <div>
                  <label htmlFor="login-email" className="block text-xs font-medium text-[#111827]">
                    Business Email
                  </label>
                  <input
                    id="login-email"
                    type="email"
                    autoComplete="email"
                    {...loginForm.register("email")}
                    className="mt-1 block w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm text-[#111827] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
                    placeholder="owner@company.in"
                  />
                  {loginForm.formState.errors.email && (
                    <p className="mt-1 text-xs text-[#DC2626]">
                      {loginForm.formState.errors.email.message}
                    </p>
                  )}
                </div>

                <div>
                  <label
                    htmlFor="login-password"
                    className="block text-xs font-medium text-[#111827]"
                  >
                    Password
                  </label>
                  <div className="relative mt-1">
                    <input
                      id="login-password"
                      type={showPassword ? "text" : "password"}
                      autoComplete="current-password"
                      {...loginForm.register("password")}
                      className="block w-full rounded-md border border-[#E2E8F0] py-2 pr-9 pl-3 text-sm text-[#111827] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((p) => !p)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      className="absolute inset-y-0 right-0 flex items-center px-2.5 text-[#64748B] hover:text-[#0F172A]"
                    >
                      {showPassword ? (
                        <EyeOff className="h-4 w-4" aria-hidden="true" />
                      ) : (
                        <Eye className="h-4 w-4" aria-hidden="true" />
                      )}
                    </button>
                  </div>
                  {loginForm.formState.errors.password && (
                    <p className="mt-1 text-xs text-[#DC2626]">
                      {loginForm.formState.errors.password.message}
                    </p>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={loginForm.formState.isSubmitting}
                  className="w-full rounded-md bg-[#2563EB] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[#1D4ED8] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:ring-offset-2 focus-visible:outline-none disabled:opacity-60"
                >
                  {loginForm.formState.isSubmitting ? "Signing in…" : "Sign in"}
                </button>
              </form>
            ) : (
              <form
                onSubmit={registerForm.handleSubmit(onRegisterSubmit)}
                className="space-y-4"
                noValidate
              >
                <div>
                  <label htmlFor="reg-name" className="block text-xs font-medium text-[#111827]">
                    Full Name
                  </label>
                  <input
                    id="reg-name"
                    type="text"
                    {...registerForm.register("full_name")}
                    className="mt-1 block w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm text-[#111827] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
                    placeholder="Rajesh Kulkarni"
                  />
                  {registerForm.formState.errors.full_name && (
                    <p className="mt-1 text-xs text-[#DC2626]">
                      {registerForm.formState.errors.full_name.message}
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="reg-org" className="block text-xs font-medium text-[#111827]">
                    Business / Organization Name
                  </label>
                  <input
                    id="reg-org"
                    type="text"
                    {...registerForm.register("organization_name")}
                    className="mt-1 block w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm text-[#111827] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
                    placeholder="Kulkarni Precision Components Pvt Ltd"
                  />
                  {registerForm.formState.errors.organization_name && (
                    <p className="mt-1 text-xs text-[#DC2626]">
                      {registerForm.formState.errors.organization_name.message}
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="reg-email" className="block text-xs font-medium text-[#111827]">
                    Business Email
                  </label>
                  <input
                    id="reg-email"
                    type="email"
                    autoComplete="email"
                    {...registerForm.register("email")}
                    className="mt-1 block w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm text-[#111827] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
                    placeholder="finance@company.in"
                  />
                  {registerForm.formState.errors.email && (
                    <p className="mt-1 text-xs text-[#DC2626]">
                      {registerForm.formState.errors.email.message}
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="reg-gstin" className="block text-xs font-medium text-[#111827]">
                    GSTIN <span className="text-[#64748B]">(Optional)</span>
                  </label>
                  <input
                    id="reg-gstin"
                    type="text"
                    maxLength={15}
                    {...registerForm.register("gstin")}
                    className="mt-1 block w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm uppercase text-[#111827] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
                    placeholder="27AABCU9603R1ZM"
                  />
                  {registerForm.formState.errors.gstin && (
                    <p className="mt-1 text-xs text-[#DC2626]">
                      {registerForm.formState.errors.gstin.message}
                    </p>
                  )}
                </div>

                <div>
                  <label
                    htmlFor="reg-password"
                    className="block text-xs font-medium text-[#111827]"
                  >
                    Password
                  </label>
                  <input
                    id="reg-password"
                    type="password"
                    autoComplete="new-password"
                    {...registerForm.register("password")}
                    className="mt-1 block w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm text-[#111827] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
                    placeholder="Minimum 8 characters"
                  />
                  {registerForm.formState.errors.password && (
                    <p className="mt-1 text-xs text-[#DC2626]">
                      {registerForm.formState.errors.password.message}
                    </p>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={registerForm.formState.isSubmitting}
                  className="w-full rounded-md bg-[#2563EB] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[#1D4ED8] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:ring-offset-2 focus-visible:outline-none disabled:opacity-60"
                >
                  {registerForm.formState.isSubmitting ? "Creating workspace…" : "Create workspace"}
                </button>
              </form>
            )}

            <div className="mt-6 border-t border-[#E2E8F0] pt-4 text-center text-xs text-[#64748B]">
              {mode === "login" ? (
                <>
                  New to CollectIQ?{" "}
                  <button
                    type="button"
                    onClick={() => {
                      setMode("register");
                      setFormError(null);
                    }}
                    className="font-medium text-[#2563EB] hover:text-[#1D4ED8] focus-visible:underline focus-visible:outline-none"
                  >
                    Create workspace
                  </button>
                </>
              ) : (
                <>
                  Already have an account?{" "}
                  <button
                    type="button"
                    onClick={() => {
                      setMode("login");
                      setFormError(null);
                    }}
                    className="font-medium text-[#2563EB] hover:text-[#1D4ED8] focus-visible:underline focus-visible:outline-none"
                  >
                    Sign in
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
