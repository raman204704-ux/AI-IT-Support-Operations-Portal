import React, { useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { Bot, Lock, Mail, User, Building, X, AlertCircle, CheckCircle2 } from 'lucide-react';
import { ApiError } from '../services/api';

interface LoginModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export const LoginModal: React.FC<LoginModalProps> = ({ isOpen, onClose }) => {
  const { login, register } = useAuth();
  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [department, setDepartment] = useState('Engineering');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const submitting = useRef(false);

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (submitting.current) return;
    const normalizedEmail = email.trim();
    if (isRegister) {
      if (!fullName.trim()) {
        setError('Please enter your full name.');
        return;
      }
      if (!normalizedEmail) {
        setError('Please enter your company email address.');
        return;
      }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizedEmail)) {
        setError('Enter a valid email address, such as name@company.com.');
        return;
      }
      if (password.length < 6) {
        setError('Your password must be at least 6 characters long.');
        return;
      }
    } else if (!normalizedEmail || !password) {
      setError('Enter your email address and password to sign in.');
      return;
    }

    submitting.current = true;
    setLoading(true);

    try {
      if (isRegister) {
        const message = await register({
          email: normalizedEmail,
          password,
          full_name: fullName.trim(),
          department: department.trim() || 'General',
        });
        setIsRegister(false);
        setPassword('');
        setSuccess(message || 'Your account has been created successfully! Please sign in to continue.');
      } else {
        await login(normalizedEmail, password);
        onClose();
      }
    } catch (err: unknown) {
      if (isRegister) {
        if (err instanceof ApiError && err.status === 409) {
          setError('This email address is already registered. Try signing in or use a different email.');
        } else if (err instanceof ApiError && err.status === 422) {
          const detail = err.message.toLowerCase();
          if (detail.includes('email')) setError('Enter a valid email address.');
          else if (detail.includes('password')) setError('Your password must be at least 6 characters long.');
          else if (detail.includes('name')) setError('Please enter your full name.');
          else setError('Check that all required information is complete and valid.');
        } else if (err instanceof ApiError && err.status >= 500) {
          setError('We couldn’t create your account right now. Please try again shortly.');
        } else {
          setError('We couldn’t reach the registration service. Check your connection and try again.');
        }
      } else if (err instanceof ApiError && err.status === 401) {
        setError('The email address or password is incorrect. Please try again.');
      } else if (err instanceof ApiError && err.status === 403) {
        setError('This account is currently unavailable. Please contact your administrator.');
      } else if (err instanceof ApiError && err.status >= 500) {
        setError('Sign-in is temporarily unavailable. Please try again shortly.');
      } else {
        setError('We couldn’t sign you in. Check your connection and try again.');
      }
    } finally {
      submitting.current = false;
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-md p-6 shadow-2xl relative">

        {/* Close Button */}
        <button
          onClick={onClose}
          disabled={loading}
          className="absolute right-4 top-4 text-slate-400 hover:text-slate-100 p-1 rounded-lg transition"
        >
          <X className="h-5 w-5" />
        </button>

        {/* Header */}
        <div className="text-center mb-6">
          <div className="h-12 w-12 rounded-xl bg-indigo-600/20 border border-indigo-500/30 flex items-center justify-center mx-auto mb-3">
            <Bot className="h-7 w-7 text-indigo-400" />
          </div>
          <h2 className="text-xl font-bold text-slate-100 tracking-tight">
            {isRegister ? 'Create Employee Account' : 'Sign in to IT Portal'}
          </h2>
          <p className="text-sm text-slate-400 mt-1">
            {isRegister
              ? 'Register your company identity'
              : 'Access the AI Assistant & IT Operations Desk'}
          </p>
        </div>

        {success && (
          <div role="status" aria-live="polite" className="mb-4 p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-sm flex items-start space-x-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
            <span>{success}</span>
          </div>
        )}

        {error && (
          <div role="alert" aria-live="assertive" className="mb-4 p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-sm flex items-center space-x-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Form */}
        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          {isRegister && (
            <>
              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Full Name</label>
                <div className="relative">
                  <User className="absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
                  <input
                    type="text"
                    required
                    value={fullName}
                    onChange={(e) => { setFullName(e.target.value); setSuccess(null); }}
                    placeholder="e.g. Alex Johnson"
                    className="w-full bg-slate-800/80 border border-slate-700 rounded-lg pl-9 pr-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-indigo-500"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Department</label>
                <div className="relative">
                  <Building className="absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
                  <input
                    type="text"
                    value={department}
                    onChange={(e) => setDepartment(e.target.value)}
                    className="w-full bg-slate-800/80 border border-slate-700 rounded-lg pl-9 pr-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-indigo-500"
                  />
                </div>
              </div>
            </>
          )}

          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">Company Email</label>
            <div className="relative">
              <Mail className="absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                type="email"
                required
                value={email}
                onChange={(e) => { setEmail(e.target.value); setSuccess(null); }}
                placeholder="name@company.com"
                className="w-full bg-slate-800/80 border border-slate-700 rounded-lg pl-9 pr-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">Password</label>
            <div className="relative">
              <Lock className="absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full bg-slate-800/80 border border-slate-700 rounded-lg pl-9 pr-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 px-4 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-medium text-sm transition shadow-lg shadow-indigo-600/30 flex items-center justify-center"
          >
            {loading ? (
              <span className="flex items-center gap-2">
                <span className="h-4 w-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />
                {isRegister ? 'Creating account...' : 'Signing in...'}
              </span>
            ) : isRegister ? 'Create Account' : 'Sign In'}
          </button>
        </form>

        <div className="mt-4 text-center">
          <button
            type="button"
            disabled={loading}
            onClick={() => {
              setIsRegister(!isRegister);
              setError(null);
              setSuccess(null);
            }}
            className="text-xs text-indigo-400 hover:underline"
          >
            {isRegister ? 'Already have an account? Sign In' : "Don't have an account? Register"}
          </button>
        </div>

      </div>
    </div>
  );
};
