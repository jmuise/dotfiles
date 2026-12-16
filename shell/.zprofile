# .zprofile — zsh login shell config
# Runs before .zshrc for login shells (SSH, ...); just pull in .zshrc.

[[ -f "$HOME/.zshrc" ]] && source "$HOME/.zshrc"
