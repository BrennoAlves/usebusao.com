/**
 * HorarioBus - Favorites System
 * Manages route favorites using localStorage
 */

const Favoritos = {
    STORAGE_KEY: 'horariobus_favoritos',

    /**
     * Get all favorites from localStorage
     * @returns {Array} Array of favorite objects
     */
    getAll: function() {
        try {
            const data = localStorage.getItem(this.STORAGE_KEY);
            return data ? JSON.parse(data) : [];
        } catch (e) {
            console.error('Error reading favorites:', e);
            return [];
        }
    },

    /**
     * Save favorites to localStorage
     * @param {Array} favorites - Array of favorite objects
     */
    save: function(favorites) {
        try {
            localStorage.setItem(this.STORAGE_KEY, JSON.stringify(favorites));
            // Backup to cookie (for 30 days)
            const expires = new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toUTCString();
            document.cookie = `horariobus_fav_backup=${encodeURIComponent(JSON.stringify(favorites))};expires=${expires};path=/;SameSite=Lax`;
        } catch (e) {
            console.error('Error saving favorites:', e);
        }
    },

    /**
     * Check if a route is favorited
     * @param {number} rotaId - Route ID
     * @returns {boolean}
     */
    isFavorito: function(rotaId) {
        const favorites = this.getAll();
        return favorites.some(f => f.rotaId === rotaId);
    },

    /**
     * Add a route to favorites
     * @param {Object} rota - Route data
     */
    add: function(rota) {
        const favorites = this.getAll();

        if (!this.isFavorito(rota.rotaId)) {
            favorites.push({
                rotaId: rota.rotaId,
                rotaNumero: rota.rotaNumero,
                rotaNome: rota.rotaNome,
                empresaSlug: rota.empresaSlug,
                empresaNome: rota.empresaNome,
                addedAt: new Date().toISOString()
            });
            this.save(favorites);
        }
    },

    /**
     * Remove a route from favorites
     * @param {number} rotaId - Route ID
     */
    remove: function(rotaId) {
        const favorites = this.getAll();
        const filtered = favorites.filter(f => f.rotaId !== rotaId);
        this.save(filtered);
    },

    /**
     * Toggle favorite status
     * @param {Object} rota - Route data
     * @returns {boolean} New favorite status
     */
    toggle: function(rota) {
        if (this.isFavorito(rota.rotaId)) {
            this.remove(rota.rotaId);
            return false;
        } else {
            this.add(rota);
            return true;
        }
    },

    /**
     * Setup the favorite button on route page
     */
    setupRotaButton: function() {
        const btn = document.getElementById('btn-favorito');
        if (!btn) return;

        const rotaId = parseInt(btn.dataset.rotaId);
        const icon = document.getElementById('favorito-icon');
        const text = document.getElementById('favorito-text');

        // Set initial state
        const updateButtonState = (isFav) => {
            if (isFav) {
                btn.classList.remove('btn-outline-warning');
                btn.classList.add('btn-danger', 'text-white');
                btn.style.backgroundColor = '#ff7675'; // Explicit red
                btn.style.color = '#fff !important';
                if (icon) icon.className = 'bi bi-trash-fill';
                if (text) text.textContent = 'Remover dos Favoritos';
            } else {
                btn.classList.remove('btn-danger', 'text-white');
                btn.classList.add('btn-outline-warning');
                btn.style.backgroundColor = '#fff';
                btn.style.color = '#000';
                if (icon) icon.className = 'bi bi-star';
                if (text) text.textContent = 'Adicionar aos Favoritos';
            }
        };

        if (this.isFavorito(rotaId)) {
            updateButtonState(true);
        }

        // Handle click
        btn.addEventListener('click', () => {
            const rota = {
                rotaId: rotaId,
                rotaNumero: btn.dataset.rotaNumero,
                rotaNome: btn.dataset.rotaNome,
                empresaSlug: btn.dataset.empresaSlug,
                empresaNome: btn.dataset.empresaNome
            };

            const isFavorito = this.toggle(rota);
            updateButtonState(isFavorito);
        });
    },

    /**
     * Fetch next schedules for a route
     * @param {number} rotaId - Route ID
     * @returns {Promise<Object>} Next schedules data
     */
    fetchProximosHorarios: async function(rotaId) {
        try {
            const response = await fetch(`/api/rotas/${rotaId}/proximos?limite=2`);
            if (!response.ok) return null;
            return await response.json();
        } catch (e) {
            console.error('Error fetching next schedules:', e);
            return null;
        }
    },

    /**
     * Format minutes remaining
     * @param {number} minutos - Minutes remaining
     * @returns {string} Formatted string
     */
    formatMinutos: function(minutos) {
        if (minutos < 60) {
            return `${minutos} min`;
        }
        const horas = Math.floor(minutos / 60);
        const mins = minutos % 60;
        return mins > 0 ? `${horas}h ${mins}min` : `${horas}h`;
    },

    /**
     * Render favorites section on home page
     */
    renderFavoritosHome: function() {
        const section = document.getElementById('favoritos-section');
        const list = document.getElementById('favoritos-list');

        if (!section || !list) return;

        const favorites = this.getAll();

        if (favorites.length === 0) {
            section.classList.add('d-none');
            return;
        }

        section.classList.remove('d-none');
        list.innerHTML = '';

        favorites.forEach(fav => {
            const col = document.createElement('div');
            col.className = 'col';
            col.innerHTML = `
                <div class="card h-100 favorito-card">
                    <div class="card-body py-2">
                        <div class="d-flex justify-content-between align-items-start mb-2">
                            <a href="/rota/${fav.rotaId}" class="text-decoration-none">
                                <span class="badge bg-primary me-2">${fav.rotaNumero}</span>
                                <span class="text-dark">${fav.rotaNome}</span>
                            </a>
                            <button class="btn btn-sm btn-danger remove-fav d-flex align-items-center justify-content-center"
                                    data-rota-id="${fav.rotaId}"
                                    title="Remover dos favoritos"
                                    style="width: 32px; height: 32px; border: 2px solid #000; border-radius: 4px;">
                                <i class="bi bi-trash-fill"></i>
                            </button>
                        </div>
                        <small class="text-muted d-block mb-2">${fav.empresaNome}</small>
                        <div class="proximos-horarios" data-rota-id="${fav.rotaId}">
                            <small class="text-muted">
                                <i class="bi bi-hourglass-split me-1"></i>Carregando...
                            </small>
                        </div>
                    </div>
                </div>
            `;
            list.appendChild(col);

            // Fetch next schedules for this route
            this.fetchProximosHorarios(fav.rotaId).then(data => {
                const container = list.querySelector(`.proximos-horarios[data-rota-id="${fav.rotaId}"]`);
                if (!container) return;

                if (!data || !data.proximos || data.proximos.length === 0) {
                    container.innerHTML = `
                        <small class="text-muted">
                            <i class="bi bi-moon me-1"></i>${data?.mensagem || 'Sem horários hoje'}
                        </small>
                    `;
                    return;
                }

                let html = '<div class="d-flex flex-column gap-1">';
                data.proximos.forEach((h, i) => {
                    const isUrgente = h.minutos_restantes <= 15;
                    // Horário anterior (saiu há X min)
                    if (h.anterior) {
                        html += `
                        <div class="d-flex justify-content-between align-items-center px-2 py-1 border border-dark" style="font-size: 0.82rem; opacity: 0.55; border-bottom: none !important;">
                            <span class="text-truncate" style="max-width: 120px;">
                                <i class="bi bi-chevron-right me-1" style="font-size: 0.65rem;"></i>${h.direcao}
                            </span>
                            <span class="ms-2">
                                ${h.anterior} <span class="text-muted">(${this.formatMinutos(h.anterior_minutos)} atrás)</span>
                            </span>
                        </div>
                        `;
                    }
                    // Próximo horário
                    html += `
                        <div class="d-flex justify-content-between align-items-center bg-light border border-dark px-2 py-1" style="font-size: 0.9rem;">
                            <span class="text-truncate fw-bold" style="max-width: 120px;">
                                <i class="bi bi-chevron-right me-1" style="font-size: 0.7rem;"></i>${h.direcao}
                            </span>
                            <span class="proximo-horario ${isUrgente ? 'urgente' : ''} mb-0 ms-2">
                                <strong>${h.hora}</strong>
                                <span class="minutos">(${this.formatMinutos(h.minutos_restantes)})</span>
                            </span>
                        </div>
                    `;
                });
                html += '</div>';
                container.innerHTML = html;
            });
        });

        // Handle remove buttons
        list.querySelectorAll('.remove-fav').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                const rotaId = parseInt(btn.dataset.rotaId);
                this.remove(rotaId);
                this.renderFavoritosHome();
            });
        });
    },

    /**
     * Mark changes as seen
     * @param {number} rotaId - Route ID
     */
    markChangesSeen: function(rotaId) {
        try {
            const key = `horariobus_changes_seen_${rotaId}`;
            localStorage.setItem(key, new Date().toISOString());
        } catch (e) {
            console.error('Error marking changes as seen:', e);
        }
    },

    /**
     * Check if changes were seen
     * @param {number} rotaId - Route ID
     * @param {string} lastChange - ISO date string of last change
     * @returns {boolean}
     */
    wereChangesSeen: function(rotaId, lastChange) {
        try {
            const key = `horariobus_changes_seen_${rotaId}`;
            const seenAt = localStorage.getItem(key);
            if (!seenAt) return false;
            return new Date(seenAt) >= new Date(lastChange);
        } catch (e) {
            return false;
        }
    },

    /**
     * Restore favorites from cookie backup if localStorage is empty
     */
    restoreFromBackup: function() {
        const favorites = this.getAll();
        if (favorites.length === 0) {
            const cookies = document.cookie.split(';');
            for (const cookie of cookies) {
                const [name, value] = cookie.trim().split('=');
                if (name === 'horariobus_fav_backup' && value) {
                    try {
                        const backup = JSON.parse(decodeURIComponent(value));
                        if (Array.isArray(backup) && backup.length > 0) {
                            this.save(backup);
                            console.log('Restored favorites from backup');
                        }
                    } catch (e) {
                        console.error('Error restoring from backup:', e);
                    }
                    break;
                }
            }
        }
    }
};

// Restore from backup on load
document.addEventListener('DOMContentLoaded', function() {
    Favoritos.restoreFromBackup();
});
