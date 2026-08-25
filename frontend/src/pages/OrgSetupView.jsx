import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { getOrgConfig, uploadOrgConfig, startOrgSetup, getSetupStatus } from '../services/api';
import { Upload, CheckCircle2, ArrowRight, GitBranch, FileText, FolderOpen, Loader2, XCircle, AlertTriangle, Eye, EyeOff, Trash2, Code2 } from 'lucide-react';

export default function OrgSetupView() {
  const navigate = useNavigate();
  const [currentStep, setCurrentStep] = useState(1);

  // -------------------------------------------------------------
  // STATE: Step 1 (Config)
  // -------------------------------------------------------------
  // uploadedFile holds the active file object. parsedConfig holds the result from backend.
  // configMode tracks whether user is uploading, editing manually, or skipping.
  const [orgConfig, setOrgConfig] = useState({
    uploadedFile: null,
    parsedConfig: null,
    configMode: 'upload', 
    manualForm: {
      orgName: '',
      domain: '',
      teams: [{ name: '', aliases: '' }, { name: '', aliases: '' }],
      terminology: [{ term: '', definition: '' }, { term: '', definition: '' }],
      systemPrompt: ''
    }
  });
  const fileInputRef = useRef(null);

  // -------------------------------------------------------------
  // STATE: Step 2 (Data Sources)
  // -------------------------------------------------------------
  // Tracks toggle states and form values for all three connectors.
  // We don't persist tokens in localStorage to avoid credential leakage; 
  // they live strictly in component memory for this session only.
  const [dataSources, setDataSources] = useState({
    github: {
      enabled: false,
      token: '',
      repos: []
    },
    githubApp: {
      enabled: false,
      orgName: '',
      appId: '',
      installationId: '',
      privateKeyPath: '',
      webhookSecret: '',
      fullSync: true
    },
    confluence: {
      enabled: false,
      url: '',
      space: '',
      username: '',
      token: ''
    },
    bulkImport: {
      enabled: false,
      path: '',
      team: '',
      category: 'wiki',
      recursive: true,
      skipExisting: true
    }
  });

  const [showToken, setShowToken] = useState({ github: false, confluence: false, githubApp: false });

  // -------------------------------------------------------------
  // STATE: Step 3 / 4 (Progress & Polling)
  // -------------------------------------------------------------
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [jobId, setJobId] = useState(null);
  const [jobStatus, setJobStatus] = useState(null);

  // On mount, check if a config already exists to potentially skip step 1.
  useEffect(() => {
    async function init() {
      const { data, error } = await getOrgConfig();
      if (!error && data?.configured) {
        setOrgConfig(prev => ({ ...prev, parsedConfig: data, configMode: 'existing' }));
      }
    }
    init();
  }, []);

  // Polling logic for Step 4
  useEffect(() => {
    let interval;
    if (currentStep === 4 && jobId) {
      const poll = async () => {
        const { data } = await getSetupStatus(jobId);
        if (data) {
          setJobStatus(data);
          if (data.status === 'completed' || data.status === 'failed') {
            // CRITICAL CLEANUP: If we don't clear the interval when the status is terminal,
            // the interval continues firing forever, causing memory leaks and React state warnings
            // if the user navigates away from the component.
            clearInterval(interval);
          }
        }
      };
      // We use polling (setInterval) instead of WebSockets because it's much simpler to implement 
      // without modifying the Django Channels stack (which requires ASGI + Redis). For a background 
      // job that takes minutes, a 3-second poll provides perfectly adequate UX without backend complexity.
      poll();
      interval = setInterval(poll, 3000);
    }
    return () => clearInterval(interval);
  }, [currentStep, jobId]);

  // Handlers for Step 1
  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const { data, error } = await uploadOrgConfig(file);
    if (!error) {
      setOrgConfig(prev => ({ ...prev, uploadedFile: file, parsedConfig: data }));
    } else {
      alert(`Upload failed: ${error}`);
    }
  };

  // Handlers for Step 2
  const addRepoRow = () => {
    setDataSources(prev => ({
      ...prev,
      github: { ...prev.github, repos: [...prev.github.repos, { url: '', branch: 'main', team: '' }] }
    }));
  };

  const updateRepoRow = (idx, field, value) => {
    setDataSources(prev => {
      const newRepos = [...prev.github.repos];
      newRepos[idx][field] = value;
      return { ...prev, github: { ...prev.github, repos: newRepos } };
    });
  };

  const removeRepoRow = (idx) => {
    setDataSources(prev => ({
      ...prev,
      github: { ...prev.github, repos: prev.github.repos.filter((_, i) => i !== idx) }
    }));
  };

  // Submission handler (Step 3 -> 4)
  const handleStartOnboarding = async () => {
    setSubmitting(true);
    setSubmitError(null);
    
    // We assemble the payload completely here rather than incrementally during the steps
    // because it guarantees the payload represents the exact current snapshot of all React state,
    // avoiding issues where users navigate backward, change a toggle, and the payload gets out of sync.
    const payload = {
      org_name: orgConfig.parsedConfig?.organisation?.name || orgConfig.manualForm.orgName || 'Default Org',
      
      github_repos: dataSources.github.enabled ? dataSources.github.repos.map(r => r.url).filter(Boolean) : [],
      github_token: dataSources.github.enabled ? dataSources.github.token : null,
      branch: dataSources.github.enabled && dataSources.github.repos.length > 0 ? dataSources.github.repos[0].branch : 'main',
      team: dataSources.github.enabled && dataSources.github.repos.length > 0 ? dataSources.github.repos[0].team : '',
      github_app: dataSources.githubApp.enabled ? {
        enabled: true,
        org_name: dataSources.githubApp.orgName,
        app_id: dataSources.githubApp.appId,
        installation_id: dataSources.githubApp.installationId,
        private_key_path: dataSources.githubApp.privateKeyPath,
        webhook_secret: dataSources.githubApp.webhookSecret,
        full_sync: dataSources.githubApp.fullSync
      } : null,
      
      confluence_url: dataSources.confluence.enabled ? dataSources.confluence.url : null,
      confluence_space: dataSources.confluence.enabled ? dataSources.confluence.space : null,
      confluence_username: dataSources.confluence.enabled ? dataSources.confluence.username : null,
      confluence_token: dataSources.confluence.enabled ? dataSources.confluence.token : null,
      
      bulk_import_path: dataSources.bulkImport.enabled ? dataSources.bulkImport.path : null,
      category: dataSources.bulkImport.enabled ? dataSources.bulkImport.category : 'wiki',
      concurrency: 4
    };

    const { data, error } = await startOrgSetup(payload);
    if (error) {
      setSubmitError(error);
      setSubmitting(false);
    } else {
      setJobId(data.job_id);
      setCurrentStep(4);
    }
  };

  // Render helpers
  const isStep1Valid = orgConfig.parsedConfig !== null || orgConfig.configMode === 'skip';
  const isStep2Valid = dataSources.github.enabled || dataSources.githubApp.enabled || dataSources.confluence.enabled || dataSources.bulkImport.enabled;

  return (
    <div className="max-w-4xl mx-auto space-y-8">
      {/* TOP: Step indicator */}
      <div className="flex items-center justify-between mb-12 relative">
        <div className="absolute left-0 top-1/2 -translate-y-1/2 w-full h-[2px] bg-slate-800 -z-10" />
        {/* Blue fill line */}
        <div className="absolute left-0 top-1/2 -translate-y-1/2 h-[2px] bg-indigo-500 -z-10 transition-all duration-500" style={{ width: `${(currentStep - 1) * 33.33}%` }} />
        
        {[1, 2, 3, 4].map(stepNum => {
          const labels = ["Org Config", "Data Sources", "Review", "Progress"];
          const isActive = currentStep === stepNum;
          const isCompleted = currentStep > stepNum;
          return (
            <div key={stepNum} className="flex flex-col items-center bg-slate-950 px-2">
              <div className={`w-10 h-10 rounded-full flex items-center justify-center font-bold text-sm transition-colors ${isActive ? 'bg-indigo-600 text-white shadow-[0_0_15px_rgba(79,70,229,0.5)]' : isCompleted ? 'bg-slate-700 text-white' : 'bg-slate-900 border-2 border-slate-700 text-slate-500'}`}>
                {isCompleted ? <CheckCircle2 className="w-5 h-5" /> : stepNum}
              </div>
              <span className={`mt-3 text-xs font-medium ${isActive ? 'text-indigo-400' : isCompleted ? 'text-slate-400' : 'text-slate-500'}`}>{labels[stepNum - 1]}</span>
            </div>
          );
        })}
      </div>

      {/* STEP 1 */}
      {currentStep === 1 && (
        <div className="space-y-6 animate-in fade-in slide-in-from-bottom-4 duration-500">
          {orgConfig.configMode === 'existing' && (
            <div className="bg-emerald-500/10 border border-emerald-500/20 rounded-lg p-4 flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-emerald-400">Org config already loaded — {orgConfig.parsedConfig?.organisation?.name}</p>
                <p className="text-xs text-emerald-500/70">You can proceed to Step 2 or upload a new config to overwrite it.</p>
              </div>
              <button onClick={() => setCurrentStep(2)} className="px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg">Use existing config</button>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="bg-slate-900/50 border border-slate-800 rounded-xl p-6 flex flex-col items-center justify-center text-center cursor-pointer hover:border-slate-600" onClick={() => fileInputRef.current?.click()}>
              <input ref={fileInputRef} type="file" accept=".yaml,.yml" className="hidden" onChange={handleFileUpload} />
              <Upload className="w-10 h-10 text-slate-500 mb-4" />
              <h3 className="text-base font-medium text-slate-200">Upload config.yaml</h3>
              <p className="text-sm text-slate-500 mt-2">Recommended: provide your org structure file.</p>
              {orgConfig.uploadedFile && <p className="mt-4 text-emerald-400 text-sm font-medium flex items-center gap-2"><CheckCircle2 className="w-4 h-4"/> {orgConfig.uploadedFile.name} loaded</p>}
            </div>
            
            <div className="bg-slate-900/50 border border-slate-800 rounded-xl p-6 flex flex-col items-center justify-center text-center">
              <h3 className="text-base font-medium text-slate-200">Skip this step</h3>
              <p className="text-sm text-slate-500 mt-2">You can use default settings and add your organization context later in settings.</p>
              <button onClick={() => { setOrgConfig(p => ({...p, configMode: 'skip'})); setCurrentStep(2); }} className="mt-4 text-indigo-400 hover:text-indigo-300 text-sm font-medium">Skip — use defaults →</button>
            </div>
          </div>

          <div className="flex justify-end pt-4">
            <button disabled={!isStep1Valid} onClick={() => setCurrentStep(2)} className="px-6 py-2.5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 disabled:hover:bg-indigo-600 text-white rounded-lg font-medium flex items-center gap-2">Next Step <ArrowRight className="w-4 h-4" /></button>
          </div>
        </div>
      )}

      {/* STEP 2 */}
      {currentStep === 2 && (
        <div className="space-y-6 animate-in fade-in slide-in-from-right-4 duration-500">
          <p className="text-sm text-slate-400 mb-2">Select the data sources you want to ingest knowledge from. You must select at least one.</p>

          {/* GitHub Card */}
          <div className={`border rounded-xl overflow-hidden transition-colors ${dataSources.github.enabled ? 'border-indigo-500/50 bg-indigo-500/5' : 'border-slate-800 bg-slate-900/50'}`}>
            <div className="px-6 py-4 flex items-center justify-between border-b border-slate-800/50">
              <div className="flex items-center gap-3">
                <GitBranch className={`w-5 h-5 ${dataSources.github.enabled ? 'text-indigo-400' : 'text-slate-500'}`} />
                <h3 className="text-base font-medium text-slate-200">GitHub Repositories</h3>
              </div>
              <label className="relative inline-flex items-center cursor-pointer">
                <input type="checkbox" className="sr-only peer" checked={dataSources.github.enabled} onChange={(e) => {
                  const enabled = e.target.checked;
                  setDataSources(p => ({ ...p, github: { ...p.github, enabled, repos: enabled && p.github.repos.length === 0 ? [{url:'', branch:'main', team:''}] : p.github.repos }}));
                }} />
                <div className="w-11 h-6 bg-slate-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-indigo-600"></div>
              </label>
            </div>
            
            {dataSources.github.enabled && (
              <div className="p-6 space-y-4">
                {dataSources.github.repos.map((repo, idx) => (
                  <div key={idx} className="flex flex-col md:flex-row gap-3">
                    <input type="text" placeholder="https://github.com/org/repo" value={repo.url} onChange={e => updateRepoRow(idx, 'url', e.target.value)} className="flex-1 bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 focus:border-indigo-500 outline-none" />
                    <input type="text" placeholder="Branch (e.g. main)" value={repo.branch} onChange={e => updateRepoRow(idx, 'branch', e.target.value)} className="w-full md:w-32 bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 focus:border-indigo-500 outline-none" />
                    <input type="text" placeholder="Team" value={repo.team} onChange={e => updateRepoRow(idx, 'team', e.target.value)} className="w-full md:w-32 bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 focus:border-indigo-500 outline-none" />
                    <button onClick={() => removeRepoRow(idx)} className="p-2 text-slate-500 hover:text-red-400 bg-slate-950 border border-slate-700 rounded-lg"><Trash2 className="w-4 h-4" /></button>
                  </div>
                ))}
                <button onClick={addRepoRow} className="text-sm text-indigo-400 font-medium hover:text-indigo-300">+ Add repository</button>
                
                <div className="pt-4 border-t border-slate-800">
                  <label className="block text-sm font-medium text-slate-300 mb-1">GitHub Personal Access Token</label>
                  <div className="relative">
                    <input type={showToken.github ? "text" : "password"} value={dataSources.github.token} onChange={e => setDataSources(p => ({...p, github: {...p.github, token: e.target.value}}))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 pr-10 focus:border-indigo-500 outline-none" />
                    <button className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500" onClick={() => setShowToken(p => ({...p, github: !p.github}))}>{showToken.github ? <EyeOff className="w-4 h-4"/> : <Eye className="w-4 h-4"/>}</button>
                  </div>
                  <p className="text-xs text-slate-500 mt-1">Stored in memory only — never persisted. Requires repo read access.</p>
                </div>
              </div>
            )}
          </div>

          <div className={`border rounded-xl overflow-hidden transition-colors ${dataSources.githubApp.enabled ? 'border-sky-500/50 bg-sky-500/5' : 'border-slate-800 bg-slate-900/50'}`}>
            <div className="px-6 py-4 flex items-center justify-between border-b border-slate-800/50">
              <div className="flex items-center gap-3">
                <Code2 className={`w-5 h-5 ${dataSources.githubApp.enabled ? 'text-sky-400' : 'text-slate-500'}`} />
                <h3 className="text-base font-medium text-slate-200">GitHub Organization App Sync</h3>
              </div>
              <label className="relative inline-flex items-center cursor-pointer">
                <input type="checkbox" className="sr-only peer" checked={dataSources.githubApp.enabled} onChange={(e) => setDataSources(p => ({ ...p, githubApp: { ...p.githubApp, enabled: e.target.checked } }))} />
                <div className="w-11 h-6 bg-slate-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-sky-600"></div>
              </label>
            </div>

            {dataSources.githubApp.enabled && (
              <div className="p-6 grid grid-cols-1 md:grid-cols-2 gap-4">
                <input type="text" placeholder="Org name" value={dataSources.githubApp.orgName} onChange={e => setDataSources(p => ({...p, githubApp: {...p.githubApp, orgName: e.target.value}}))} className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200" />
                <input type="text" placeholder="App ID" value={dataSources.githubApp.appId} onChange={e => setDataSources(p => ({...p, githubApp: {...p.githubApp, appId: e.target.value}}))} className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200" />
                <input type="text" placeholder="Installation ID" value={dataSources.githubApp.installationId} onChange={e => setDataSources(p => ({...p, githubApp: {...p.githubApp, installationId: e.target.value}}))} className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200" />
                <div className="relative">
                  <input type={showToken.githubApp ? "text" : "password"} placeholder="Webhook secret" value={dataSources.githubApp.webhookSecret} onChange={e => setDataSources(p => ({...p, githubApp: {...p.githubApp, webhookSecret: e.target.value}}))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 pr-10" />
                  <button className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500" onClick={() => setShowToken(p => ({...p, githubApp: !p.githubApp}))}>{showToken.githubApp ? <EyeOff className="w-4 h-4"/> : <Eye className="w-4 h-4"/>}</button>
                </div>
                <input type="text" placeholder="/path/to/private-key.pem" value={dataSources.githubApp.privateKeyPath} onChange={e => setDataSources(p => ({...p, githubApp: {...p.githubApp, privateKeyPath: e.target.value}}))} className="md:col-span-2 bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200" />
                <label className="md:col-span-2 flex items-center gap-2 text-sm text-slate-400">
                  <input type="checkbox" checked={dataSources.githubApp.fullSync} onChange={e => setDataSources(p => ({...p, githubApp: {...p.githubApp, fullSync: e.target.checked}}))} />
                  Run full sync on first onboarding
                </label>
              </div>
            )}
          </div>

          {/* Confluence Card */}
          <div className={`border rounded-xl overflow-hidden transition-colors ${dataSources.confluence.enabled ? 'border-sky-500/50 bg-sky-500/5' : 'border-slate-800 bg-slate-900/50'}`}>
            <div className="px-6 py-4 flex items-center justify-between border-b border-slate-800/50">
              <div className="flex items-center gap-3">
                <FileText className={`w-5 h-5 ${dataSources.confluence.enabled ? 'text-sky-400' : 'text-slate-500'}`} />
                <h3 className="text-base font-medium text-slate-200">Confluence Space</h3>
              </div>
              <label className="relative inline-flex items-center cursor-pointer">
                <input type="checkbox" className="sr-only peer" checked={dataSources.confluence.enabled} onChange={(e) => setDataSources(p => ({...p, confluence: {...p.confluence, enabled: e.target.checked}}))} />
                <div className="w-11 h-6 bg-slate-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-sky-500"></div>
              </label>
            </div>
            
            {dataSources.confluence.enabled && (
              <div className="p-6 grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Base URL</label>
                  <input type="text" placeholder="https://company.atlassian.net" value={dataSources.confluence.url} onChange={e => setDataSources(p => ({...p, confluence: {...p.confluence, url: e.target.value}}))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Space Key</label>
                  <input type="text" placeholder="ENG" value={dataSources.confluence.space} onChange={e => setDataSources(p => ({...p, confluence: {...p.confluence, space: e.target.value.toUpperCase()}}))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 uppercase" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Username / Email</label>
                  <input type="text" placeholder="admin@company.com" value={dataSources.confluence.username} onChange={e => setDataSources(p => ({...p, confluence: {...p.confluence, username: e.target.value}}))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">API Token</label>
                  <div className="relative">
                    <input type={showToken.confluence ? "text" : "password"} value={dataSources.confluence.token} onChange={e => setDataSources(p => ({...p, confluence: {...p.confluence, token: e.target.value}}))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 pr-10" />
                    <button className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500" onClick={() => setShowToken(p => ({...p, confluence: !p.confluence}))}>{showToken.confluence ? <EyeOff className="w-4 h-4"/> : <Eye className="w-4 h-4"/>}</button>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Bulk Import Card */}
          <div className={`border rounded-xl overflow-hidden transition-colors ${dataSources.bulkImport.enabled ? 'border-emerald-500/50 bg-emerald-500/5' : 'border-slate-800 bg-slate-900/50'}`}>
            <div className="px-6 py-4 flex items-center justify-between border-b border-slate-800/50">
              <div className="flex items-center gap-3">
                <FolderOpen className={`w-5 h-5 ${dataSources.bulkImport.enabled ? 'text-emerald-400' : 'text-slate-500'}`} />
                <h3 className="text-base font-medium text-slate-200">Bulk Directory Import</h3>
              </div>
              <label className="relative inline-flex items-center cursor-pointer">
                <input type="checkbox" className="sr-only peer" checked={dataSources.bulkImport.enabled} onChange={(e) => setDataSources(p => ({...p, bulkImport: {...p.bulkImport, enabled: e.target.checked}}))} />
                <div className="w-11 h-6 bg-slate-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-emerald-500"></div>
              </label>
            </div>
            
            {dataSources.bulkImport.enabled && (
              <div className="p-6 space-y-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Server Absolute Path</label>
                  <input type="text" placeholder="/var/data/company-docs" value={dataSources.bulkImport.path} onChange={e => setDataSources(p => ({...p, bulkImport: {...p.bulkImport, path: e.target.value}}))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200" />
                </div>
                <div className="bg-yellow-500/10 border border-yellow-500/20 rounded-lg p-3 flex gap-2">
                  <AlertTriangle className="w-4 h-4 text-yellow-500 shrink-0 mt-0.5" />
                  <p className="text-xs text-yellow-200">This path must exist on the server running the Django application. If using Docker, ensure the folder is mounted as a volume.</p>
                </div>
              </div>
            )}
          </div>

          <div className="flex justify-between pt-4 border-t border-slate-800">
            <button onClick={() => setCurrentStep(1)} className="px-6 py-2.5 text-slate-400 hover:text-slate-200 rounded-lg font-medium">Back</button>
            <button disabled={!isStep2Valid} onClick={() => setCurrentStep(3)} className="px-6 py-2.5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg font-medium flex items-center gap-2">Review <ArrowRight className="w-4 h-4" /></button>
          </div>
        </div>
      )}

      {/* STEP 3 */}
      {currentStep === 3 && (
        <div className="space-y-6 animate-in fade-in slide-in-from-right-4 duration-500">
          {submitError && (
            <div className="bg-red-500/10 border border-red-500/20 rounded-lg p-4 text-sm text-red-400">
              Failed to start onboarding: {submitError}
            </div>
          )}

          <div className="bg-slate-900/50 border border-slate-800 rounded-xl overflow-hidden">
            <div className="p-6 border-b border-slate-800">
              <h3 className="text-sm font-semibold text-slate-400 uppercase tracking-wider mb-4">Org Configuration</h3>
              <p className="text-lg text-slate-200 font-medium">
                {orgConfig.parsedConfig?.organisation?.name || 'Default Configuration'}
              </p>
            </div>
            
            <div className="p-6">
              <h3 className="text-sm font-semibold text-slate-400 uppercase tracking-wider mb-4">Data Sources</h3>
              <div className="space-y-3">
                <div className="flex items-center gap-3">
                  {dataSources.github.enabled ? <CheckCircle2 className="w-5 h-5 text-emerald-500"/> : <XCircle className="w-5 h-5 text-slate-600"/>}
                  <span className="text-slate-300 text-sm">GitHub: {dataSources.github.enabled ? `${dataSources.github.repos.length} repos` : 'not configured'}</span>
                </div>
                <div className="flex items-center gap-3">
                  {dataSources.confluence.enabled ? <CheckCircle2 className="w-5 h-5 text-emerald-500"/> : <XCircle className="w-5 h-5 text-slate-600"/>}
                  <span className="text-slate-300 text-sm">Confluence: {dataSources.confluence.enabled ? dataSources.confluence.space : 'not configured'}</span>
                </div>
                <div className="flex items-center gap-3">
                  {dataSources.bulkImport.enabled ? <CheckCircle2 className="w-5 h-5 text-emerald-500"/> : <XCircle className="w-5 h-5 text-slate-600"/>}
                  <span className="text-slate-300 text-sm">Bulk Import: {dataSources.bulkImport.enabled ? dataSources.bulkImport.path : 'not configured'}</span>
                </div>
              </div>
            </div>
          </div>

          <div className="bg-sky-500/10 border border-sky-500/20 rounded-lg p-4 text-sm text-sky-200">
            Estimated processing time: 5–30 minutes depending on document count. You can navigate away — the job runs in the background and you can check status on this page later.
          </div>

          <div className="flex justify-between pt-4">
            <button disabled={submitting} onClick={() => setCurrentStep(2)} className="px-6 py-2.5 text-slate-400 hover:text-slate-200 rounded-lg font-medium">← Back to edit</button>
            <button disabled={submitting} onClick={handleStartOnboarding} className="px-8 py-2.5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-70 text-white rounded-lg font-medium flex items-center gap-2">
              {submitting ? <><Loader2 className="w-4 h-4 animate-spin"/> Starting...</> : <>🚀 Start onboarding</>}
            </button>
          </div>
        </div>
      )}

      {/* STEP 4 */}
      {currentStep === 4 && jobStatus && (
        <div className="space-y-6 animate-in fade-in zoom-in-95 duration-500">
          
          {(jobStatus.status === 'in_progress' || jobStatus.status === 'pending') && (
            <div className="bg-slate-900/50 border border-slate-800 rounded-xl p-8 text-center space-y-6">
              <h2 className="text-lg font-medium text-slate-200">Indexing documents...</h2>
              
              <div className="w-full h-4 bg-slate-800 rounded-full overflow-hidden relative">
                <div 
                  className="absolute top-0 left-0 h-full bg-indigo-500 transition-all duration-1000 ease-out"
                  style={{ width: jobStatus.total_documents > 0 ? `${(jobStatus.indexed / jobStatus.total_documents) * 100}%` : '0%' }}
                />
                {jobStatus.total_documents === 0 && (
                  <div className="absolute inset-0 bg-[linear-gradient(90deg,transparent,rgba(255,255,255,0.2),transparent)] w-[200%] animate-[shimmer_2s_infinite]" />
                )}
              </div>

              <div className="grid grid-cols-3 gap-4">
                <div className="bg-slate-950 border border-slate-800 rounded-lg p-4">
                  <span className="text-2xl font-bold text-emerald-400">{jobStatus.indexed}</span>
                  <p className="text-xs text-slate-500 uppercase tracking-wider mt-1">Indexed</p>
                </div>
                <div className="bg-slate-950 border border-slate-800 rounded-lg p-4">
                  <span className="text-2xl font-bold text-red-400">{jobStatus.failed}</span>
                  <p className="text-xs text-slate-500 uppercase tracking-wider mt-1">Failed</p>
                </div>
                <div className="bg-slate-950 border border-slate-800 rounded-lg p-4">
                  <span className="text-2xl font-bold text-sky-400">{jobStatus.total_documents > 0 ? jobStatus.total_documents - jobStatus.indexed - jobStatus.failed : '0'}</span>
                  <p className="text-xs text-slate-500 uppercase tracking-wider mt-1">Remaining</p>
                </div>
              </div>
              <p className="text-sm text-slate-400">Estimated completion: {jobStatus.estimated_completion}</p>
            </div>
          )}

          {jobStatus.status === 'completed' && (
            <div className="bg-emerald-500/10 border border-emerald-500/20 rounded-xl p-8 text-center space-y-6 animate-in zoom-in duration-300">
              <div className="w-16 h-16 bg-emerald-500/20 rounded-full flex items-center justify-center mx-auto animate-[bounce_0.5s_ease-out]">
                <CheckCircle2 className="w-8 h-8 text-emerald-500" />
              </div>
              <h2 className="text-2xl font-bold text-emerald-400">Onboarding complete!</h2>
              <p className="text-slate-300">{jobStatus.indexed} documents indexed successfully.</p>
              
              <div className="flex justify-center gap-4 pt-4">
                <button onClick={() => navigate('/documents')} className="px-6 py-2.5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg font-medium transition-colors">View Documents</button>
                <button onClick={() => navigate('/')} className="px-6 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg font-medium transition-colors">Go to Search →</button>
              </div>
            </div>
          )}

          {jobStatus.status === 'failed' && (
            <div className="bg-red-500/10 border border-red-500/20 rounded-xl p-8 text-center space-y-6 animate-in zoom-in duration-300">
              <div className="w-16 h-16 bg-red-500/20 rounded-full flex items-center justify-center mx-auto">
                <XCircle className="w-8 h-8 text-red-500" />
              </div>
              <h2 className="text-2xl font-bold text-red-400">Onboarding failed</h2>
              <p className="text-slate-300">{jobStatus.error_message || 'An unknown error occurred.'}</p>
              
              <div className="flex justify-center gap-4 pt-4">
                <button onClick={() => { setCurrentStep(1); setJobId(null); setJobStatus(null); }} className="px-6 py-2.5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg font-medium transition-colors">← Try again</button>
              </div>
            </div>
          )}

        </div>
      )}
    </div>
  );
}
