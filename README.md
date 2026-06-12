# FileForge

Web app for converting common files to Markdown (`.md`) or structured Python pickle (`.pkl`) packages.

## Supported inputs

- Markdown and plain text
- CSV and TSV
- JSON
- XML
- Excel (`.xlsx`, `.xlsm`)
- HTML
- PDF with selectable text

Pickle is output-only. Loading pickle files from untrusted sources is unsafe because deserialization can execute code. Scanned or image-only PDFs require OCR before conversion.

## Run locally

```powershell
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:8000`.

## Deploy from GitHub to Vercel

### 1. Create the GitHub repository

Create an empty repository at <https://github.com/new>. Do not add a README, `.gitignore`, or license because those files already exist here.

Then run from this project folder:

```powershell
git init
git add .
git commit -m "Initial FileForge deployment"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/fileforge.git
git push -u origin main
```

Replace `YOUR_USERNAME` with your GitHub username. If Git asks you to authenticate, sign in through the browser or use a GitHub personal access token instead of a password.

### 2. Import into Vercel

1. Sign in at <https://vercel.com/new>.
2. Connect the GitHub account that owns the repository.
3. Select the `fileforge` repository and click **Import**.
4. Leave **Framework Preset** as `Other`.
5. Leave **Root Directory** as `./`.
6. Do not add build or output commands.
7. Click **Deploy**.

Vercel detects `api/index.py` as a Python Flask Function, serves the frontend from `public/`, and installs packages from `requirements.txt`.

Every later push to `main` creates a new production deployment:

```powershell
git add .
git commit -m "Describe the update"
git push
```

## Deployment limits

Vercel Functions limit request and response bodies to 4.5 MB. FileForge uses a 3 MB upload limit because converted files are returned inside the API response. For larger files, deploy the app to a persistent Python host or add direct object-storage uploads.

## Pickle schema

Each `.pkl` contains:

- `schema`
- `source_filename`
- `source_format`
- `created_at`
- `markdown`
- `data`
