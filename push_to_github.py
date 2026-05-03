import os
import subprocess
import sys
import urllib.request
import json
import zipfile
import shutil

def run_cmd(cmd):
    print(f"\n> {cmd}")
    # Don't capture output for interactive commands so the user can see prompts
    result = subprocess.run(cmd, shell=True)
    if result.returncode != 0:
        print(f"❌ Command failed with exit code {result.returncode}")
        sys.exit(result.returncode)

def run_cmd_capture(cmd):
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return result

def get_gh_executable():
    """Finds gh in PATH or downloads a portable version."""
    try:
        subprocess.run("gh --version", shell=True, check=True, capture_output=True)
        return "gh"  # Exists in PATH
    except subprocess.CalledProcessError:
        pass

    # Download portable gh
    gh_dir = os.path.join(os.getcwd(), "gh_portable")
    
    # Try to find inside extracted dir if we already downloaded it
    if os.path.exists(gh_dir):
        for root, dirs, files in os.walk(gh_dir):
            if "gh.exe" in files:
                return os.path.join(root, "gh.exe")

    print("🌐 GitHub CLI not found in PATH. Downloading portable version directly from GitHub...")
    os.makedirs(gh_dir, exist_ok=True)
    
    try:
        # Get latest release info
        req = urllib.request.Request("https://api.github.com/repos/cli/cli/releases/latest")
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode())
            
        # Find Windows amd64 zip
        download_url = None
        for asset in data.get("assets", []):
            if "windows_amd64.zip" in asset["name"]:
                download_url = asset["browser_download_url"]
                break
                
        if not download_url:
            print("❌ Could not find Windows download link for GitHub CLI.")
            sys.exit(1)
            
        zip_path = os.path.join(gh_dir, "gh.zip")
        print(f"⬇️ Downloading from {download_url}...")
        urllib.request.urlretrieve(download_url, zip_path)
        
        print("📦 Extracting...")
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(gh_dir)
            
        os.remove(zip_path)
        
        # Find the exe
        for root, dirs, files in os.walk(gh_dir):
            if "gh.exe" in files:
                print("✅ Portable GitHub CLI ready.")
                return os.path.join(root, "gh.exe")
                
    except Exception as e:
        print(f"❌ Failed to download portable GitHub CLI: {e}")
        sys.exit(1)
        
    return None

def main():
    print("🚀 Starting GitHub Push Process...")
    
    # Check if git is installed
    try:
        subprocess.run("git --version", shell=True, check=True, capture_output=True)
    except subprocess.CalledProcessError:
        print("❌ Git is not installed or not in PATH. Please install Git first.")
        sys.exit(1)

    gh_exe = get_gh_executable()
    if not gh_exe:
        print("❌ Could not obtain GitHub CLI.")
        sys.exit(1)

    # Wipe existing .git to prevent bloated repo from the previous stuck run
    git_dir = os.path.join(os.getcwd(), ".git")
    if os.path.exists(git_dir):
        print("🧹 Cleaning up old interrupted git process...")
        # change permissions so we can delete readonly files inside .git
        def remove_readonly(func, path, excinfo):
            os.chmod(path, 0o777)
            func(path)
        shutil.rmtree(git_dir, onerror=remove_readonly)

    # Initialize fresh git
    run_cmd("git init")

    # Fix dubious ownership error
    cwd_forward_slashes = os.getcwd().replace("\\", "/")
    print(f"🔧 Marking {cwd_forward_slashes} as safe directory to fix ownership errors...")
    run_cmd(f'git config --global --add safe.directory "{cwd_forward_slashes}"')
    run_cmd('git config --global --add safe.directory *')

    # Add all files (will now respect .gitignore)
    run_cmd("git add .")

    # Check if there are changes to commit
    status = run_cmd_capture("git status --porcelain").stdout.strip()
    if status:
        run_cmd('git commit -m "Add paper downloading and conversion scripts"')
    else:
        print("✅ No new changes to commit.")

    # Check authentication
    print("🔐 Checking GitHub authentication...")
    auth_check = run_cmd_capture(f'"{gh_exe}" auth status')
    if auth_check.returncode != 0:
        print("\n⚠️ You are not logged into GitHub CLI. Follow the prompt below to log in:")
        run_cmd(f'"{gh_exe}" auth login')

    # Check if remote already exists
    remotes = run_cmd_capture("git remote").stdout.strip()
    if "origin" not in remotes:
        # Create and push repo using gh
        print("🌐 Creating 'Scrapers' repository on GitHub and pushing...")
        run_cmd(f'"{gh_exe}" repo create Scrapers --public --source=. --remote=origin --push')
        print("🎉 Successfully created and pushed to GitHub!")
    else:
        print("🌐 Pushing to existing origin...")
        run_cmd("git push -u origin HEAD")
        print("🎉 Successfully pushed to GitHub!")

if __name__ == "__main__":
    main()
