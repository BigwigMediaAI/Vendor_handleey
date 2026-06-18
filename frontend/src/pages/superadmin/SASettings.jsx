import { useEffect, useState } from 'react';
import { authApi, superAdminApi } from '../../api';
import { toast } from 'sonner';
import { KeyRound, Loader2, Eye, EyeOff, CheckCircle, MapPin, Save } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/card';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Label } from '../../components/ui/label';

function ChangePasswordCard() {
  const [form, setForm] = useState({ current_password: '', new_password: '', confirm_password: '' });
  const [show, setShow] = useState({ current: false, new: false, confirm: false });
  const [loading, setLoading] = useState(false);
  const [success, setSuccess] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.current_password || !form.new_password || !form.confirm_password) {
      return toast.error('All fields are required');
    }
    if (form.new_password !== form.confirm_password) {
      return toast.error('New passwords do not match');
    }
    if (form.new_password.length < 6) {
      return toast.error('Password must be at least 6 characters');
    }
    setLoading(true);
    try {
      await authApi.changePassword(form);
      toast.success('Password updated successfully');
      setSuccess(true);
      setForm({ current_password: '', new_password: '', confirm_password: '' });
      setTimeout(() => setSuccess(false), 3000);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update password');
    } finally {
      setLoading(false);
    }
  };

  const renderField = (field, label, showKey) => (
    <div key={field}>
      <label className="block text-sm font-medium mb-1.5">{label}</label>
      <div className="relative">
        <input
          type={show[showKey] ? 'text' : 'password'}
          value={form[field]}
          onChange={e => setForm(f => ({ ...f, [field]: e.target.value }))}
          className="w-full px-3 py-2.5 pr-10 rounded-lg border border-input bg-background text-sm focus:outline-none focus:ring-2 focus:ring-ring transition-all"
          placeholder="••••••••"
          data-testid={`${field}-input`}
        />
        <button
          type="button"
          onClick={() => setShow(s => ({ ...s, [showKey]: !s[showKey] }))}
          className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
        >
          {show[showKey] ? <EyeOff size={15} /> : <Eye size={15} />}
        </button>
      </div>
    </div>
  );

  return (
    <Card className="max-w-md">
      <CardHeader className="pb-3">
        <CardTitle className="text-base flex items-center gap-2" style={{ fontFamily: 'Manrope' }}>
          <KeyRound size={16} className="text-primary" /> Change Password
        </CardTitle>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-4">
          {renderField('current_password', 'Current Password', 'current')}
          {renderField('new_password', 'New Password', 'new')}
          {renderField('confirm_password', 'Confirm New Password', 'confirm')}
          <Button type="submit" disabled={loading} className="w-full gap-2" data-testid="change-password-btn">
            {loading ? <Loader2 size={14} className="animate-spin" /> : success ? <CheckCircle size={14} /> : <KeyRound size={14} />}
            {loading ? 'Updating...' : success ? 'Updated!' : 'Update Password'}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export default function SASettings() {
  return (
    <div className="space-y-6 p-6 sm:p-8 max-w-4xl mx-auto">
      <div>
        <h1 className="text-2xl font-bold" style={{ fontFamily: 'Manrope' }}>Settings</h1>
        <p className="text-sm text-muted-foreground">Manage your Super Admin account and Critiquee-wide defaults</p>
      </div>
      <GlobalPlacesKeyCard />
      <ChangePasswordCard />
    </div>
  );
}

function GlobalPlacesKeyCard() {
  const [status, setStatus] = useState({ google_places_api_key_set: false, google_places_api_key_masked: null });
  const [newKey, setNewKey] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [showKey, setShowKey] = useState(false);

  useEffect(() => {
    let cancelled = false;
    superAdminApi.getGlobalSettings()
      .then(({ data }) => { if (!cancelled) setStatus(data); })
      .catch(() => toast.error('Failed to load global settings'))
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const save = async () => {
    setSaving(true);
    try {
      await superAdminApi.updateGlobalSettings({ google_places_api_key: newKey.trim() });
      const { data } = await superAdminApi.getGlobalSettings();
      setStatus(data);
      setNewKey('');
      toast.success(newKey.trim() ? 'Places API key saved' : 'Places API key cleared');
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to save');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center gap-2 text-base">
          <MapPin size={16} /> Global Google Places API Key
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-xs text-muted-foreground leading-relaxed">
          One key shared by <strong>all clients</strong> that are not attached to a vendor. Each vendor manages
          their own key separately for their own clients. Business admins inherit this key automatically — no per-client setup needed.
        </p>
        {loading ? (
          <Loader2 className="animate-spin text-muted-foreground" size={16} />
        ) : (
          <>
            {status.google_places_api_key_set ? (
              <div className="flex items-center gap-2 text-sm text-emerald-600 dark:text-emerald-400">
                <CheckCircle size={14} /> Configured ({status.google_places_api_key_masked})
              </div>
            ) : (
              <div className="text-sm text-amber-600 dark:text-amber-400">No key set — non-vendor clients will be unable to use Google Places features.</div>
            )}
            <div className="space-y-1.5">
              <Label className="text-xs">{status.google_places_api_key_set ? 'Replace with new key' : 'New API Key'}</Label>
              <div className="relative">
                <Input
                  type={showKey ? 'text' : 'password'}
                  value={newKey}
                  onChange={(e) => setNewKey(e.target.value)}
                  placeholder="AIza…"
                  className="pr-9 font-mono text-xs"
                  data-testid="sa-global-places-input"
                />
                <button type="button" onClick={() => setShowKey(s => !s)} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground">
                  {showKey ? <EyeOff size={14} /> : <Eye size={14} />}
                </button>
              </div>
            </div>
            <div className="flex items-center justify-between gap-2 pt-1">
              {status.google_places_api_key_set && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={async () => {
                    if (!window.confirm('Clear the global Places API key? Non-vendor clients will stop working.')) return;
                    setSaving(true);
                    try {
                      await superAdminApi.updateGlobalSettings({ google_places_api_key: '' });
                      const { data } = await superAdminApi.getGlobalSettings();
                      setStatus(data); setNewKey('');
                      toast.success('Key cleared');
                    } finally { setSaving(false); }
                  }}
                  className="text-destructive"
                  data-testid="sa-global-places-clear-btn"
                >
                  Clear
                </Button>
              )}
              <Button onClick={save} disabled={saving || !newKey.trim()} className="gap-2 ml-auto" data-testid="sa-global-places-save-btn">
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                Save
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
