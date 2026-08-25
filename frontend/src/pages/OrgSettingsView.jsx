import React, { useState, useEffect, useRef } from 'react';
import { Upload, Download, AlertTriangle, CheckCircle, Trash2, Edit2, Plus, X, Info } from 'lucide-react';
import { getOrgConfig, uploadOrgConfig, updateOrgConfig, clearOrgConfig } from '../services/api';

export default function OrgSettingsView() {
  const [loading, setLoading] = useState(true);
  const [config, setConfig] = useState(null);
  const [configured, setConfigured] = useState(false);

  // Upload state
  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploadError, setUploadError] = useState(null);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef(null);

  // Edit states
  const [editTeamIndex, setEditTeamIndex] = useState(null);
  const [teamForm, setTeamForm] = useState({ name: '', aliases: [] });
  const [aliasInput, setAliasInput] = useState('');

  const [editTermIndex, setEditTermIndex] = useState(null);
  const [termForm, setTermForm] = useState({ term: '', definition: '' });

  const [editContext, setEditContext] = useState(false);
  const [contextForm, setContextForm] = useState('');

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);

  // Fetch initial config on mount
  useEffect(() => {
    fetchConfig();
  }, []);

  const fetchConfig = async () => {
    setLoading(true);
    const { data, error } = await getOrgConfig();
    if (!error && data?.configured) {
      setConfig(data);
      setConfigured(true);
    } else {
      setConfigured(false);
      setConfig(null);
    }
    setLoading(false);
  };

  const handleClearConfig = async () => {
    if (window.confirm("This will remove all team aliases and terminology from the AI context. Are you sure?")) {
      await clearOrgConfig();
      fetchConfig();
    }
  };

  // Drag and drop handlers
  const handleDrag = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') setDragActive(true);
    else if (e.type === 'dragleave') setDragActive(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      const file = e.dataTransfer.files[0];
      if (file.name.endsWith('.yaml') || file.name.endsWith('.yml')) {
        setSelectedFile(file);
        setUploadError(null);
      } else {
        setUploadError("Only .yaml or .yml files are accepted.");
      }
    }
  };

  const handleFileChange = (e) => {
    if (e.target.files && e.target.files[0]) {
      setSelectedFile(e.target.files[0]);
      setUploadError(null);
    }
  };

  const handleUpload = async () => {
    if (!selectedFile) return;
    setUploading(true);
    setUploadError(null);
    const { data, error } = await uploadOrgConfig(selectedFile);
    if (error) {
      setUploadError(error);
    } else {
      setSelectedFile(null);
      await fetchConfig();
    }
    setUploading(false);
  };

  // Download sample logic
  const handleDownloadSample = () => {
    const sampleYamlString = `organisation:
  name: "Your Company Engineering"
  domain: "describe your domain here"
  teams:
    - name: "Backend"
      aliases: ["server team", "API team"]
    - name: "DevOps"
      aliases: ["infra", "platform team"]
  terminology:
    JWT: "JSON Web Token"
    ADR: "Architecture Decision Record"
  system_prompt_addition: |
    Add any domain context here. For example: This org uses
    AWS for all cloud infrastructure.
  doc_categories:
    - ADR
    - runbook
    - postmortem
    - wiki
    - readme`;
    // createObjectURL creates a temporary URL bound to the document's window.
    // It allows us to download data generated in JS without hitting the backend.
    const blob = new Blob([sampleYamlString], { type: 'text/yaml' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'sample_org_config.yaml';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    // We revoke the URL immediately to free up browser memory, as it's no longer needed.
    URL.revokeObjectURL(url);
  };

  // Full config save helper
  const saveFullConfig = async (updatedConfigData) => {
    setSaving(true);
    setSaveError(null);
    const { data, error } = await updateOrgConfig(updatedConfigData);
    if (error) {
      setSaveError(error);
      setSaving(false);
      return false;
    }
    setConfig(data);
    setConfigured(true);
    setSaving(false);
    return true;
  };

  // Team editing handlers
  const startEditTeam = (index) => {
    setSaveError(null);
    setEditTeamIndex(index);
    if (index === 'new') {
      setTeamForm({ name: '', aliases: [] });
    } else {
      const t = config.organisation.teams[index];
      setTeamForm({ name: t.name, aliases: t.aliases || [] });
    }
  };

  const handleAliasKeyDown = (e) => {
    if (e.key === 'Enter' && aliasInput.trim()) {
      e.preventDefault();
      if (!teamForm.aliases.includes(aliasInput.trim())) {
        setTeamForm({ ...teamForm, aliases: [...teamForm.aliases, aliasInput.trim()] });
      }
      setAliasInput('');
    } else if (e.key === 'Backspace' && !aliasInput && teamForm.aliases.length > 0) {
      const newAliases = [...teamForm.aliases];
      newAliases.pop();
      setTeamForm({ ...teamForm, aliases: newAliases });
    }
  };

  const saveTeam = async () => {
    if (!teamForm.name.trim()) {
      setSaveError("Team name cannot be empty");
      return;
    }
    const newConfig = JSON.parse(JSON.stringify(config));
    if (editTeamIndex === 'new') {
      newConfig.organisation.teams.push(teamForm);
    } else {
      newConfig.organisation.teams[editTeamIndex] = teamForm;
    }
    if (await saveFullConfig(newConfig)) {
      setEditTeamIndex(null);
    }
  };

  const deleteTeam = async (index) => {
    if (!window.confirm("Delete this team?")) return;
    const newConfig = JSON.parse(JSON.stringify(config));
    newConfig.organisation.teams.splice(index, 1);
    await saveFullConfig(newConfig);
  };

  // Terminology editing handlers
  const startEditTerm = (key, def) => {
    setSaveError(null);
    setEditTermIndex(key);
    setTermForm({ term: key, definition: def });
  };

  const saveTerm = async () => {
    if (!termForm.term.trim()) {
      setSaveError("Term cannot be empty");
      return;
    }
    const newConfig = JSON.parse(JSON.stringify(config));
    if (!newConfig.organisation.terminology) newConfig.organisation.terminology = {};
    if (editTermIndex !== termForm.term && editTermIndex !== 'new') {
      delete newConfig.organisation.terminology[editTermIndex];
    }
    newConfig.organisation.terminology[termForm.term] = termForm.definition;
    if (await saveFullConfig(newConfig)) {
      setEditTermIndex(null);
    }
  };

  const deleteTerm = async (key) => {
    if (!window.confirm(`Delete ${key}? [Yes] [No]`)) return;
    const newConfig = JSON.parse(JSON.stringify(config));
    delete newConfig.organisation.terminology[key];
    await saveFullConfig(newConfig);
  };

  // AI Context handlers
  const saveContext = async () => {
    const newConfig = JSON.parse(JSON.stringify(config));
    newConfig.organisation.system_prompt_addition = contextForm;
    if (await saveFullConfig(newConfig)) {
      setEditContext(false);
    }
  };

  if (loading) {
    return (
      <div className="animate-pulse space-y-6">
        <div className="h-16 bg-slate-800 rounded-lg"></div>
        <div className="h-48 bg-slate-800 rounded-lg"></div>
        <div className="h-64 bg-slate-800 rounded-lg"></div>
      </div>
    );
  }

  const teamsCount = config?.organisation?.teams?.length || 0;
  const termsCount = Object.keys(config?.organisation?.terminology || {}).length;
  const aiContextWords = config?.organisation?.system_prompt_addition?.split(/\s+/).filter(w => w.length > 0).length || 0;

  return (
    <div className="space-y-8 max-w-5xl">
      {/* SECTION 1: Status Banner */}
      {!configured ? (
        <div className="bg-yellow-500/10 border border-yellow-500/20 rounded-lg p-4 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-yellow-500 mt-0.5" />
          <p className="text-sm text-yellow-200">
            No org config loaded. The system is using default settings. Upload a config.yaml to enable team filters, terminology injection, and domain-aware AI context.
          </p>
        </div>
      ) : (
        <div className="bg-emerald-500/10 border border-emerald-500/20 rounded-lg p-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <CheckCircle className="w-5 h-5 text-emerald-500" />
            <p className="text-sm text-emerald-200">
              <span className="font-semibold">{config?.organisation?.name || 'Config'}</span> — configured {new Date(config.uploaded_at).toLocaleDateString()}
            </p>
          </div>
          <button onClick={handleClearConfig} className="text-xs text-red-400 hover:text-red-300 font-medium px-3 py-1.5 hover:bg-red-500/10 rounded transition-colors">
            Clear config
          </button>
        </div>
      )}

      {/* SECTION 2: Upload Zone */}
      <section className="space-y-4">
        <h2 className="text-lg font-medium text-slate-200">Configuration File</h2>
        
        <div 
          className={`border-2 border-dashed rounded-xl p-8 flex flex-col items-center justify-center transition-colors cursor-pointer
            ${dragActive ? 'border-indigo-500 bg-indigo-500/5' : 'border-slate-700 bg-slate-800/20 hover:border-slate-600'}
            ${selectedFile ? 'border-emerald-500/50 bg-emerald-500/5' : ''}
          `}
          onDragEnter={handleDrag}
          onDragLeave={handleDrag}
          onDragOver={handleDrag}
          onDrop={handleDrop}
          onClick={() => !selectedFile && fileInputRef.current?.click()}
        >
          <input ref={fileInputRef} type="file" accept=".yaml,.yml" className="hidden" onChange={handleFileChange} />
          
          {selectedFile ? (
            <div className="text-center space-y-3">
              <div className="w-12 h-12 bg-emerald-500/20 rounded-full flex items-center justify-center mx-auto">
                <CheckCircle className="w-6 h-6 text-emerald-500" />
              </div>
              <div>
                <p className="text-sm font-medium text-slate-200">{selectedFile.name}</p>
                <p className="text-xs text-slate-500">{(selectedFile.size / 1024).toFixed(1)} KB</p>
              </div>
              <div className="flex items-center justify-center gap-3 pt-2">
                <button 
                  onClick={(e) => { e.stopPropagation(); handleUpload(); }}
                  disabled={uploading}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-sm font-medium rounded-lg transition-colors"
                >
                  {uploading ? 'Uploading...' : 'Upload & Apply'}
                </button>
                <button 
                  onClick={(e) => { e.stopPropagation(); setSelectedFile(null); }}
                  className="px-4 py-2 text-slate-400 hover:text-slate-200 text-sm font-medium transition-colors"
                >
                  Remove
                </button>
              </div>
            </div>
          ) : (
            <div className="text-center space-y-2 pointer-events-none">
              <Upload className="w-8 h-8 text-slate-500 mx-auto mb-3" />
              <p className="text-sm font-medium text-slate-300">Drag your org_config.yaml here</p>
              <p className="text-xs text-slate-500">or click to browse (.yaml or .yml only)</p>
            </div>
          )}
        </div>

        {uploadError && (
          <p className="text-sm text-red-400">{uploadError}</p>
        )}

        {configured && !selectedFile && !uploading && (
          <div className="bg-emerald-500/5 border border-emerald-500/10 rounded-lg p-4">
            <p className="text-sm text-emerald-400 font-medium">Config loaded — {config?.organisation?.name}</p>
            <p className="text-xs text-emerald-500/70 mt-1">{teamsCount} teams · {termsCount} terms · AI context: {aiContextWords} words</p>
          </div>
        )}

        <div>
          <button onClick={handleDownloadSample} className="inline-flex items-center gap-2 text-sm text-slate-400 hover:text-slate-200 font-medium transition-colors">
            <Download className="w-4 h-4" /> Download sample config
          </button>
        </div>
      </section>

      {/* SECTION 3: Live Config Editor */}
      {configured && (
        <section className="grid grid-cols-1 lg:grid-cols-3 gap-6 pt-6 border-t border-slate-800">
          
          {/* SUBSECTION A: Teams */}
          <div className="lg:col-span-3 space-y-4">
            <div className="flex items-center gap-3">
              <h3 className="text-base font-semibold text-slate-200">Teams</h3>
              <span className="px-2 py-0.5 rounded-full bg-slate-800 text-slate-400 text-xs font-medium">{teamsCount} configured</span>
            </div>
            <div className="border border-slate-800 rounded-lg overflow-hidden bg-slate-900/50">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-800/50 text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="px-4 py-3 font-medium">Team name</th>
                    <th className="px-4 py-3 font-medium">Aliases</th>
                    <th className="px-4 py-3 font-medium w-32">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/50">
                  {config?.organisation?.teams?.length === 0 && editTeamIndex !== 'new' && (
                    <tr><td colSpan="3" className="px-4 py-4 text-center text-slate-500">No teams configured.</td></tr>
                  )}
                  {config?.organisation?.teams?.map((team, idx) => (
                    <tr key={idx} className="group hover:bg-slate-800/30">
                      {editTeamIndex === idx ? (
                        <td colSpan="3" className="px-4 py-3">
                          <div className="flex flex-col gap-3">
                            <div className="flex items-start gap-4">
                              <input 
                                type="text" 
                                value={teamForm.name} 
                                onChange={(e) => setTeamForm({...teamForm, name: e.target.value})}
                                className="flex-1 bg-slate-950 border border-slate-700 rounded-md px-3 py-1.5 text-slate-200 focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 outline-none"
                                placeholder="Team Name"
                              />
                              <div className="flex-2 min-w-0 bg-slate-950 border border-slate-700 rounded-md px-2 py-1.5 flex flex-wrap gap-2 items-center">
                                {teamForm.aliases.map((alias, aIdx) => (
                                  <span key={aIdx} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-xs">
                                    {alias}
                                    <button onClick={() => setTeamForm({...teamForm, aliases: teamForm.aliases.filter((_, i) => i !== aIdx)})} className="hover:text-red-400"><X className="w-3 h-3" /></button>
                                  </span>
                                ))}
                                <input 
                                  type="text" 
                                  value={aliasInput}
                                  onChange={(e) => setAliasInput(e.target.value)}
                                  onKeyDown={handleAliasKeyDown}
                                  className="bg-transparent outline-none text-slate-200 text-sm w-32 placeholder:text-slate-600"
                                  placeholder="Type alias, press Enter"
                                />
                              </div>
                            </div>
                            {saveError && <p className="text-xs text-red-400">{saveError}</p>}
                            <div className="flex gap-2 justify-end">
                              <button onClick={() => setEditTeamIndex(null)} className="px-3 py-1.5 text-xs font-medium text-slate-400 hover:text-slate-200">Cancel</button>
                              <button onClick={saveTeam} disabled={saving} className="px-3 py-1.5 text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white rounded-md disabled:opacity-50">Save</button>
                            </div>
                          </div>
                        </td>
                      ) : (
                        <>
                          <td className="px-4 py-3 font-medium text-slate-300">{team.name}</td>
                          <td className="px-4 py-3">
                            <div className="flex flex-wrap gap-2">
                              {team.aliases?.map((a, i) => <span key={i} className="px-2 py-0.5 rounded-full bg-slate-800 text-slate-400 text-xs">{a}</span>)}
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-3 opacity-0 group-hover:opacity-100 transition-opacity">
                              <button onClick={() => startEditTeam(idx)} className="text-slate-500 hover:text-indigo-400"><Edit2 className="w-4 h-4" /></button>
                              <button onClick={() => deleteTeam(idx)} className="text-slate-500 hover:text-red-400"><Trash2 className="w-4 h-4" /></button>
                            </div>
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                  {editTeamIndex === 'new' && (
                    <tr className="bg-slate-800/30">
                      <td colSpan="3" className="px-4 py-3">
                        <div className="flex flex-col gap-3">
                          <div className="flex items-start gap-4">
                            <input 
                              type="text" 
                              value={teamForm.name} 
                              onChange={(e) => setTeamForm({...teamForm, name: e.target.value})}
                              className="flex-1 bg-slate-950 border border-slate-700 rounded-md px-3 py-1.5 text-slate-200 focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 outline-none"
                              placeholder="Team Name"
                            />
                            <div className="flex-2 min-w-0 bg-slate-950 border border-slate-700 rounded-md px-2 py-1.5 flex flex-wrap gap-2 items-center">
                              {teamForm.aliases.map((alias, aIdx) => (
                                <span key={aIdx} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-xs">
                                  {alias}
                                  <button onClick={() => setTeamForm({...teamForm, aliases: teamForm.aliases.filter((_, i) => i !== aIdx)})} className="hover:text-red-400"><X className="w-3 h-3" /></button>
                                </span>
                              ))}
                              <input 
                                type="text" 
                                value={aliasInput}
                                onChange={(e) => setAliasInput(e.target.value)}
                                onKeyDown={handleAliasKeyDown}
                                className="bg-transparent outline-none text-slate-200 text-sm w-32 placeholder:text-slate-600"
                                placeholder="Type alias, press Enter"
                              />
                            </div>
                          </div>
                          {saveError && <p className="text-xs text-red-400">{saveError}</p>}
                          <div className="flex gap-2 justify-end">
                            <button onClick={() => setEditTeamIndex(null)} className="px-3 py-1.5 text-xs font-medium text-slate-400 hover:text-slate-200">Cancel</button>
                            <button onClick={saveTeam} disabled={saving} className="px-3 py-1.5 text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white rounded-md disabled:opacity-50">Save</button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
              {editTeamIndex !== 'new' && (
                <div className="p-2 border-t border-slate-800/50">
                  <button onClick={() => startEditTeam('new')} className="w-full py-1.5 flex items-center justify-center gap-2 text-sm text-slate-400 hover:text-slate-200 hover:bg-slate-800/50 rounded-md transition-colors">
                    <Plus className="w-4 h-4" /> Add team
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* SUBSECTION B: Terminology */}
          <div className="lg:col-span-2 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <h3 className="text-base font-semibold text-slate-200">Terminology</h3>
                <span className="px-2 py-0.5 rounded-full bg-slate-800 text-slate-400 text-xs font-medium">{termsCount} terms</span>
              </div>
              <button onClick={() => startEditTerm('new', '')} className="text-xs font-medium text-indigo-400 hover:text-indigo-300 flex items-center gap-1"><Plus className="w-3 h-3" /> Add term</button>
            </div>
            
            <div className="border border-slate-800 rounded-lg overflow-hidden bg-slate-900/50">
              <table className="w-full text-left text-sm">
                <tbody className="divide-y divide-slate-800/50">
                  {termsCount === 0 && editTermIndex !== 'new' && (
                    <tr><td colSpan="3" className="px-4 py-4 text-center text-slate-500">No terms defined.</td></tr>
                  )}
                  {Object.entries(config?.organisation?.terminology || {}).map(([key, def]) => (
                    <tr key={key} className="group hover:bg-slate-800/30">
                      {editTermIndex === key ? (
                        <td colSpan="3" className="px-4 py-3">
                          <div className="flex flex-col gap-2">
                            <input value={termForm.term} onChange={e => setTermForm({...termForm, term: e.target.value})} className="bg-slate-950 border border-slate-700 rounded-md px-3 py-1.5 text-slate-200" placeholder="Term (e.g. JWT)" />
                            <input value={termForm.definition} onChange={e => setTermForm({...termForm, definition: e.target.value})} className="bg-slate-950 border border-slate-700 rounded-md px-3 py-1.5 text-slate-200" placeholder="Definition" />
                            <div className="flex justify-end gap-2 mt-1">
                              <button onClick={() => setEditTermIndex(null)} className="px-3 py-1 text-xs text-slate-400">Cancel</button>
                              <button onClick={saveTerm} className="px-3 py-1 text-xs bg-indigo-600 text-white rounded">Save</button>
                            </div>
                          </div>
                        </td>
                      ) : (
                        <>
                          <td className="px-4 py-3 font-mono text-slate-300 w-1/4 align-top">{key}</td>
                          <td className="px-4 py-3 text-slate-400">{def}</td>
                          <td className="px-4 py-3 w-20 text-right align-top">
                            <div className="flex items-center gap-3 opacity-0 group-hover:opacity-100 transition-opacity justify-end">
                              <button onClick={() => startEditTerm(key, def)} className="text-slate-500 hover:text-indigo-400"><Edit2 className="w-4 h-4" /></button>
                              <button onClick={() => deleteTerm(key)} className="text-slate-500 hover:text-red-400"><Trash2 className="w-4 h-4" /></button>
                            </div>
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                  {editTermIndex === 'new' && (
                    <tr className="bg-slate-800/30">
                      <td colSpan="3" className="px-4 py-3">
                        <div className="flex flex-col gap-2">
                          <input value={termForm.term} onChange={e => setTermForm({...termForm, term: e.target.value})} className="bg-slate-950 border border-slate-700 rounded-md px-3 py-1.5 text-slate-200" placeholder="Term (e.g. JWT)" />
                          <input value={termForm.definition} onChange={e => setTermForm({...termForm, definition: e.target.value})} className="bg-slate-950 border border-slate-700 rounded-md px-3 py-1.5 text-slate-200" placeholder="Definition" />
                          <div className="flex justify-end gap-2 mt-1">
                            <button onClick={() => setEditTermIndex(null)} className="px-3 py-1 text-xs text-slate-400">Cancel</button>
                            <button onClick={saveTerm} className="px-3 py-1 text-xs bg-indigo-600 text-white rounded">Save</button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* SUBSECTION C: AI Context */}
          <div className="lg:col-span-1 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-200">AI Context</h3>
              {!editContext && <button onClick={() => { setEditContext(true); setContextForm(config?.organisation?.system_prompt_addition || ''); }} className="text-xs font-medium text-indigo-400 hover:text-indigo-300">Edit</button>}
            </div>
            
            {editContext ? (
              <div className="space-y-3">
                <textarea
                  value={contextForm}
                  onChange={(e) => setContextForm(e.target.value)}
                  className="w-full h-40 bg-slate-950 border border-slate-700 rounded-lg p-3 text-sm text-slate-200 focus:border-indigo-500 outline-none resize-none"
                  placeholder="Additional context to append to the system prompt..."
                />
                <div className="flex items-center justify-between">
                  <span className={`text-xs font-medium ${contextForm.length > 250 ? 'text-red-400' : contextForm.length > 200 ? 'text-yellow-400' : 'text-emerald-400'}`}>
                    {contextForm.length} / 200 characters {contextForm.length > 250 ? '— too long' : contextForm.length > 200 ? '— consider shortening' : ''}
                  </span>
                  <div className="flex gap-2">
                    <button onClick={() => setEditContext(false)} className="px-3 py-1 text-xs text-slate-400 hover:text-slate-200">Cancel</button>
                    <button onClick={saveContext} disabled={saving} className="px-3 py-1 text-xs bg-indigo-600 hover:bg-indigo-700 text-white rounded">Save</button>
                  </div>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="bg-slate-800/50 border border-slate-800 rounded-lg p-4 text-sm text-slate-300 whitespace-pre-wrap">
                  {config?.organisation?.system_prompt_addition || <span className="text-slate-500 italic">No additional context provided.</span>}
                </div>
                <p className="text-xs text-slate-500 flex items-start gap-1.5">
                  <Info className="w-4 h-4 shrink-0" />
                  This text is prepended to every AI prompt. Keep it under 200 words for optimal context window usage.
                </p>
              </div>
            )}
          </div>
        </section>
      )}

      {/* SECTION 4: Integration Preview */}
      {configured && (
        <section className="pt-6 border-t border-slate-800">
          <div className="bg-slate-900/50 border border-slate-800 rounded-xl p-6">
            <h3 className="text-base font-semibold text-slate-200 mb-6">What this config does</h3>
            
            <div className="space-y-6">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <p className="text-sm font-medium text-slate-400">Search filter options:</p>
                <div className="md:col-span-2 flex flex-wrap gap-2">
                  {config?.organisation?.teams?.slice(0, 4).map(t => (
                    <span key={t.name} className="px-2.5 py-1 rounded bg-indigo-500/10 text-indigo-300 text-xs font-medium border border-indigo-500/20">{t.name}</span>
                  ))}
                  {config?.organisation?.teams?.length > 4 && (
                    <span className="px-2.5 py-1 rounded bg-slate-800 text-slate-400 text-xs font-medium border border-slate-700">and {config.organisation.teams.length - 4} more</span>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <p className="text-sm font-medium text-slate-400">Alias resolution examples:</p>
                <div className="md:col-span-2 space-y-2">
                  {config?.organisation?.teams?.filter(t => t.aliases?.length).slice(0, 3).map(t => (
                    <p key={t.name} className="text-sm text-slate-300">
                      <code className="text-indigo-400">'{t.aliases[0]}'</code> → {t.name} team documents
                    </p>
                  ))}
                  {config?.organisation?.teams?.filter(t => t.aliases?.length).length > 3 && (
                    <p className="text-xs text-slate-500 cursor-pointer hover:text-slate-300 transition-colors">show all examples</p>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <p className="text-sm font-medium text-slate-400">Terminology in AI context:</p>
                <div className="md:col-span-2 space-y-2">
                  {Object.entries(config?.organisation?.terminology || {}).slice(0, 4).map(([k, v]) => (
                    <p key={k} className="text-sm text-slate-300">
                      <span className="font-mono text-emerald-400">{k}</span>: {v}
                    </p>
                  ))}
                  {Object.keys(config?.organisation?.terminology || {}).length > 4 && (
                    <p className="text-xs text-slate-500 cursor-pointer hover:text-slate-300 transition-colors">show all {termsCount} terms</p>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <p className="text-sm font-medium text-slate-400">Domain context:</p>
                <div className="md:col-span-2">
                  <p className="text-sm text-slate-300 italic">
                    "{config?.organisation?.system_prompt_addition?.slice(0, 100) || ''}..."
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
