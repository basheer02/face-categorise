document.addEventListener('DOMContentLoaded', () => {

    // ─── Lightbox ──────────────────────────────────────────────────────────
    const lightbox = document.getElementById('lightbox');
    const lightboxImg = document.getElementById('lightbox-img');
    document.getElementById('lightbox-close').addEventListener('click', closeLightbox);
    lightbox.addEventListener('click', e => { if (e.target === lightbox) closeLightbox(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closeLightbox(); });

    function openLightbox(src) {
        lightboxImg.src = src;
        lightbox.classList.remove('hidden');
        document.body.style.overflow = 'hidden';
    }
    function closeLightbox() {
        lightbox.classList.add('hidden');
        lightboxImg.src = '';
        document.body.style.overflow = '';
    }

    // ─── Photo card factory ────────────────────────────────────────────────
    function createPhotoCard(imgUrl) {
        const card = document.createElement('div');
        card.className = 'gallery-card';

        const img = document.createElement('img');
        img.src = imgUrl;
        img.loading = 'lazy';
        img.alt = 'Event photo';
        img.addEventListener('click', () => openLightbox(imgUrl));

        const dlBtn = document.createElement('a');
        dlBtn.className = 'download-btn';
        dlBtn.href = imgUrl;
        dlBtn.download = '';
        dlBtn.title = 'Download';
        dlBtn.addEventListener('click', e => e.stopPropagation());
        dlBtn.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
            <polyline points="7 10 12 15 17 10"/>
            <line x1="12" y1="15" x2="12" y2="3"/>
        </svg>`;

        card.appendChild(img);
        card.appendChild(dlBtn);
        return card;
    }

    // ─── Drag & Drop helper ────────────────────────────────────────────────
    function setupDropzone(dropzoneId, inputId, onDrop) {
        const dropzone = document.getElementById(dropzoneId);
        const input = document.getElementById(inputId);
        dropzone.addEventListener('click', () => input.click());
        dropzone.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
        dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
        dropzone.addEventListener('drop', e => {
            e.preventDefault();
            dropzone.classList.remove('dragover');
            if (e.dataTransfer.files.length > 0) onDrop(e.dataTransfer.files);
        });
        input.addEventListener('change', e => { if (e.target.files.length > 0) onDrop(e.target.files); });
    }

    // ─── Main nav tabs ─────────────────────────────────────────────────────
    document.querySelectorAll('.nav-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            const targetId = btn.getAttribute('data-target');
            document.querySelectorAll('.view').forEach(v => {
                v.classList.remove('active');
                if (v.id === targetId) v.classList.add('active');
            });
            if (targetId === 'photographer-view') {
                loadExistingPhotos();
            }
        });
    });

    // ─── Sub-tabs ──────────────────────────────────────────────────────────
    document.querySelectorAll('.sub-tab-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.sub-tab-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            const target = btn.getAttribute('data-subtab');
            document.querySelectorAll('.sub-tab-content').forEach(c => {
                c.classList.add('hidden');
                if (c.id === target) c.classList.remove('hidden');
            });
            if (target === 'photos-tab') loadExistingPhotos();
            if (target === 'organised-tab') runClusterAndShowGrid();
        });
    });

    // ─── Photos Tab ────────────────────────────────────────────────────────
    const eventPhotosGallery = document.getElementById('event-photos-gallery');
    const eventPhotosArea = document.getElementById('event-photos-area');
    const eventPhotoCount = document.getElementById('event-photo-count');

    async function loadExistingPhotos() {
        try {
            const res = await fetch('/api/photos');
            const data = await res.json();
            if (data.photos && data.photos.length > 0) {
                eventPhotosGallery.innerHTML = '';
                data.photos.forEach(url => eventPhotosGallery.appendChild(createPhotoCard(url)));
                eventPhotoCount.textContent = data.photos.length;
                eventPhotosArea.classList.remove('hidden');
            } else {
                eventPhotosArea.classList.add('hidden');
            }
        } catch (e) { console.error('Photo load failed:', e); }
    }

    // ─── Organised Tab ─────────────────────────────────────────────────────
    const clusterLoader = document.getElementById('cluster-loader');
    const clusterStatusText = document.getElementById('cluster-status-text');
    const peopleArea = document.getElementById('people-area');
    const peopleGrid = document.getElementById('people-grid');
    const peopleCount = document.getElementById('people-count');
    const personDetail = document.getElementById('person-detail');
    const personPhotosGallery = document.getElementById('person-photos-gallery');
    const personDetailTitle = document.getElementById('person-detail-title');

    document.getElementById('person-back-btn').addEventListener('click', () => {
        personDetail.classList.add('hidden');
        peopleArea.classList.remove('hidden');
    });

    async function runClusterAndShowGrid() {
        // Show loader, hide grid
        clusterLoader.classList.remove('hidden');
        peopleArea.classList.add('hidden');
        personDetail.classList.add('hidden');
        clusterStatusText.textContent = 'Grouping faces — please wait...';

        try {
            // First check if there are already persons
            const personsRes = await fetch('/api/persons');
            const personsData = await personsRes.json();

            // Run clustering (fast if nothing to do, slow only if unassigned faces exist)
            const clusterRes = await fetch('/api/cluster', { method: 'POST' });
            const clusterData = await clusterRes.json();

            if (clusterData.still_processing) {
                clusterStatusText.textContent = `⏳ Face extraction still running (${clusterData.faces_extracted} faces so far). Please wait and come back.`;
                return;
            }

            // Load final persons list
            const finalRes = await fetch('/api/persons');
            const finalData = await finalRes.json();

            clusterLoader.classList.add('hidden');

            if (finalData.persons && finalData.persons.length > 0) {
                renderPeopleGrid(finalData.persons);
            } else {
                // Show empty state
                peopleCount.textContent = '0';
                peopleGrid.innerHTML = '<p style="color:var(--text-secondary);grid-column:1/-1;text-align:center;padding:3rem 1rem;">No faces found yet.<br>Upload some event photos first.</p>';
                peopleArea.classList.remove('hidden');
            }
        } catch (e) {
            clusterStatusText.textContent = `❌ Error: ${e.message}`;
        }
    }

    // Silent background cluster (after upload, don't show loading in organised tab)
    async function clusterInBackground() {
        try { await fetch('/api/cluster', { method: 'POST' }); } catch (_) { }
    }

    function renderPeopleGrid(persons) {
        peopleGrid.innerHTML = '';
        peopleCount.textContent = persons.length;
        persons.forEach(person => {
            const card = document.createElement('div');
            card.className = 'person-card';

            const img = document.createElement('img');
            img.src = `/api/persons/${person.id}/thumbnail?t=${Date.now()}`;
            img.alt = person.label;
            img.loading = 'lazy';

            const label = document.createElement('span');
            label.className = 'person-label';
            label.textContent = person.label || `Person ${person.id}`;

            card.appendChild(img);
            card.appendChild(label);
            card.addEventListener('click', () => openPersonDetail(person));
            peopleGrid.appendChild(card);
        });
        peopleArea.classList.remove('hidden');
    }

    async function openPersonDetail(person) {
        peopleArea.classList.add('hidden');
        personDetail.classList.remove('hidden');
        personDetailTitle.textContent = person.label || `Person ${person.id}`;
        personPhotosGallery.innerHTML = '<p style="color:var(--text-secondary)">Loading...</p>';

        try {
            const res = await fetch(`/api/persons/${person.id}/photos`);
            const data = await res.json();
            personPhotosGallery.innerHTML = '';
            if (!data.photos || data.photos.length === 0) {
                personPhotosGallery.innerHTML = '<p style="color:var(--text-secondary);grid-column:1/-1;text-align:center;padding:2rem;">No photos found for this person yet.</p>';
            } else {
                data.photos.forEach(url => personPhotosGallery.appendChild(createPhotoCard(url)));
            }
        } catch (e) {
            personPhotosGallery.innerHTML = '<p style="color:#ff7b72">Error loading photos.</p>';
        }
    }

    // ─── Photographer Upload ────────────────────────────────────────────────
    setupDropzone('event-dropzone', 'event-input', async (files) => {
        const formData = new FormData();
        Array.from(files).forEach(f => formData.append('files', f));

        const statusEl = document.getElementById('event-status');
        const dropzone = document.getElementById('event-dropzone');
        const statusText = document.getElementById('event-status-text');
        const progressFill = document.getElementById('event-progress-fill');

        dropzone.classList.add('hidden');
        statusEl.classList.remove('hidden');
        progressFill.style.width = '30%';

        try {
            const res = await fetch('/api/photos', { method: 'POST', body: formData });
            progressFill.style.width = '80%';
            if (res.ok) {
                progressFill.style.width = '100%';
                statusText.innerHTML = `✅ ${files.length} photo${files.length > 1 ? 's' : ''} uploaded. Faces are being extracted...`;
                await loadExistingPhotos();
                // Fire-and-forget cluster after giving extraction a moment
                setTimeout(clusterInBackground, 20000);
                setTimeout(() => {
                    statusEl.classList.add('hidden');
                    dropzone.classList.remove('hidden');
                    progressFill.style.width = '0%';
                    document.getElementById('event-input').value = '';
                }, 4000);
            } else {
                throw new Error('Upload failed');
            }
        } catch (error) {
            statusText.innerHTML = `❌ Error: ${error.message}`;
            statusText.style.color = '#ff7b72';
            setTimeout(() => {
                statusEl.classList.add('hidden');
                dropzone.classList.remove('hidden');
                statusText.style.color = '';
            }, 3000);
        }
    });

    // ─── Attendee Search ───────────────────────────────────────────────────
    setupDropzone('selfie-dropzone', 'selfie-input', async (files) => {
        const file = files[0];
        if (!file) return;

        const formData = new FormData();
        formData.append('file', file);

        const dropzone = document.getElementById('selfie-dropzone');
        const loader = document.getElementById('selfie-loader');
        const resultsArea = document.getElementById('results-area');
        const gallery = document.getElementById('matches-gallery');
        const matchCount = document.getElementById('match-count');
        const existingBtn = resultsArea.querySelector('.scan-again-btn');
        if (existingBtn) existingBtn.remove();

        dropzone.classList.add('hidden');
        resultsArea.classList.add('hidden');
        loader.classList.remove('hidden');

        try {
            const res = await fetch('/api/search', { method: 'POST', body: formData });
            const data = await res.json();
            if (!res.ok) throw new Error(data.error || 'Failed to search');

            gallery.innerHTML = '';
            matchCount.textContent = data.matches.length;

            if (data.matches.length === 0) {
                gallery.innerHTML = '<p style="color:var(--text-secondary);grid-column:1/-1;text-align:center;padding:2rem;">No matches found. Try another selfie or upload more event photos.</p>';
            } else {
                data.matches.forEach(url => gallery.appendChild(createPhotoCard(url)));
            }

            loader.classList.add('hidden');
            resultsArea.classList.remove('hidden');

            const again = document.createElement('button');
            again.className = 'nav-btn scan-again-btn';
            again.style.cssText = 'margin-top:1rem;background:rgba(255,255,255,0.1);';
            again.textContent = 'Scan Another Selfie';
            again.onclick = () => {
                resultsArea.classList.add('hidden');
                gallery.innerHTML = '';
                dropzone.classList.remove('hidden');
                again.remove();
            };
            resultsArea.appendChild(again);
        } catch (error) {
            alert(`Error: ${error.message}`);
            loader.classList.add('hidden');
            dropzone.classList.remove('hidden');
        } finally {
            document.getElementById('selfie-input').value = '';
        }
    });

    // ─── Init ──────────────────────────────────────────────────────────────
    loadExistingPhotos();
});
